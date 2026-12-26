"""The ``routing`` block: bindings, inbound host, agent-to-agent, post-to-chat.

Implements Decisions 13-15, 22-23 and 28. It is the
:class:`prakta_sdk.ChannelHost` the SDK installs at startup, so channel
plugins call ``prakta_sdk.inbound(...)`` and land here without importing the
server.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import inspect
import logging
import re
import time
import uuid
import weakref
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, cast

from psycopg import AsyncConnection

from prakta import Facade
from prakta.agents import Agents
from prakta.db import Database
from prakta.live import Live
from prakta.noeta_host import NoetaHost, TaskEvent
from prakta.plugins import Plugins
from prakta.things import Things
from prakta_sdk import CallbackResult, InboundMessage, OutboundMessage

from . import framing, store
from .extension import CONVERSATION_KEY, PLACE_KEY, RoutingExtension
from .framing import ChatLine
from .received import before_files, with_files, without_places
from .values import (
    BACKGROUND_CAP,
    FALLBACK_AGENT,
    OWNER_ACCOUNT_SIGNATURE,
    Cause,
    Delivery,
)
from .web import WEB_CHANNEL, WebChannel

log = logging.getLogger("prakta.routing")

#: Live topic of binding changes (``upsert`` a binding, ``remove`` ``{id}``).
BINDINGS_TOPIC = "bindings"

#: How long handing a conversation over waits for its running turn to stop.
END_TIMEOUT = 20.0

_SLASH_AI = re.compile(r"(?<!\S)/ai(?!\S)")
_CONTINUATION = re.compile(r"^(.*)\.(\d+)$")
_active_channel: contextvars.ContextVar[str] = contextvars.ContextVar(
    "prakta_routing_active_channel", default=""
)

SendFn = Callable[[OutboundMessage], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class _Channel:
    name: str
    sender: Any
    send: SendFn
    owner_account: bool
    reply_to: bool
    mentions: bool


@dataclass(frozen=True, slots=True)
class _Route:
    agent_id: str
    place_kind: str  # owner_dm | chat
    binding: store.Row | None
    wakes: bool
    text: str


def _owner() -> dict[str, Any]:
    return {"kind": "owner", "id": "owner"}


def _speaker_for(msg: InboundMessage) -> dict[str, Any]:
    if msg.is_owner:
        return _owner()
    return {
        "kind": "person",
        "id": f"person:{msg.channel}:{msg.sender_id}",
        "name": msg.sender_name or msg.sender_id,
    }


def _ends_turn(event: TaskEvent) -> bool:
    return event.type == "TaskEnded" or (event.type == "Waiting" and event.data["on"] == "input")


def _line(row: store.Row) -> ChatLine:
    return ChatLine(
        message_id=row["message_id"],
        sender_id=row["sender_id"],
        sender_name=row["sender_name"],
        text=row["text"],
        is_owner=row["is_owner"],
        reply_to_id=row["reply_to_id"],
        sent_at=row["sent_at"],
        topic_id=row["topic_id"],
    )


class Routing(Facade):
    """Resolves inbound messages to bindings and delivers them.

    Owns bindings (channel + chat/match -> agent + wake mode ``at|all``,
    allowlist, group note and note version) and one conversation per agent
    x place (owner DM across channels and the web, an outside chat, another
    agent, a job), each a noeta task with continuation segments.

    Invariants:

    * Unbound chats: only the owner's messages reach the assistant: their
      DMs, and in a group a message that @-mentions the bot or says ``/ai``
      (a chat conversation, so an outsider one). Strangers there and in
      unbound DMs are ignored until bound. On owner-account channels an
      unregistered chat enters only through the owner's own message
      containing ``/ai``. Every unbound chat seen is recorded
      (:meth:`unbound_chats`).
    * Messages are deduped by (channel, chat, message id) here, because
      noeta's dedupe resets per segment (Decision 23).
    * Every message put into a noeta inbox records a turn cause through the
      things block (Decision 22) and is sent with ``when="now"``: mid-turn it
      joins the running turn, otherwise it opens one.
    * In ``at`` groups, messages that don't wake the agent are buffered and
      enter the conversation at most once: with the next wake (the latest
      :data:`BACKGROUND_CAP`; older ones are only counted) or, while a turn
      runs, injected into it.
    * Outbound text goes out only in turns woken by a chat message, to the
      waking message's chat; other turns post only through the post tool.
    * Every chat conversation (``place_kind`` chat: bound groups, other
      people's DMs, the owner's @ in an unbound group) is an outsider
      conversation, marked with the noeta host before its first task is
      created; :meth:`is_outsider` answers for any task.
    * Outsider-ness travels with "tell agent": a message from an outsider
      conversation goes into the pair's outsider conversation, never the
      owner-only one, so an exchange begun with outsiders stays outsider
      however far it is passed on.
    """

    dependencies = (Database, NoetaHost, Agents, Plugins, Things, Live)

    def __init__(
        self,
        db: Database,
        noeta_host: NoetaHost,
        agents: Agents,
        plugins: Plugins,
        things: Things,
        live: Live | None,
    ) -> None:
        self.db = db
        self.noeta_host = noeta_host
        self.agents = agents
        self.plugins = plugins
        self.things = things
        self.live = live
        #: The agent unbound owner messages go to (the general settings'
        #: fallback agent).
        self.fallback_agent = FALLBACK_AGENT
        self._channels: dict[str, _Channel] = {}
        #: channel id -> the plugin bringing it, where they differ.
        self._plugins: dict[str, str] = {}
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._recovery_task: asyncio.Task[None] | None = None
        self._add_channel(WEB_CHANNEL, WebChannel())
        #: Owner-account sends not yet committed (or whose echo races the
        #: commit): (channel, chat_id, topic_id, full_text, monotonic expiry).
        #: Lets echo detection recognise chunk slices before the send row is
        #: visible.
        self._pending_sends: list[tuple[str, str, str, str, float]] = []
        #: Inline-button press handlers registered by blocks (asks).
        self._callback_handlers: list[Callable[[Any], Any]] = []
        #: Returning True means the handler consumed a message (e.g. a numbered
        #: ask answer); it must not also reach the agent.
        self._chat_listeners: list[Callable[[str, str], None]] = []
        self._inbound_handlers: list[Callable[[InboundMessage], Awaitable[bool]]] = []

    def register_callback_handler(self, handler: Callable[[Any], Any]) -> None:
        # Asks registers itself at construction and the composition root has
        # historically registered the same bound method explicitly.
        if handler not in self._callback_handlers:
            self._callback_handlers.append(handler)

    def register_inbound_handler(
        self, handler: Callable[[InboundMessage], Awaitable[bool]]
    ) -> None:
        if handler not in self._inbound_handlers:
            self._inbound_handlers.append(handler)

    def on_chat_message(self, listener: Callable[[str, str], None]) -> None:
        """Call ``listener(conversation id, sender id)`` after someone other
        than the owner wrote in a chat a Bot answers in."""
        self._chat_listeners.append(listener)

    async def callback(self, event: Any) -> CallbackResult:
        """Dispatch a channel inline-button press to registered handlers."""
        for handler in list(self._callback_handlers):
            name = getattr(handler, "__name__", str(handler))
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    result = await result
            except Exception:
                log.exception("routing: callback handler %s failed", name)
                return CallbackResult(
                    handled=True,
                    ok=False,
                    toast="Answer failed; the ask is still open. Try again.",
                )
            if isinstance(result, CallbackResult) and result.handled:
                return result
            if result is True:
                return CallbackResult(handled=True, ok=True, clear=True)
        return CallbackResult()

    def _remember_send_text(self, channel: str, chat_id: str, topic_id: str, text: str) -> None:
        now = time.monotonic()
        self._pending_sends = [item for item in self._pending_sends if item[4] > now][-200:]
        self._pending_sends.append((channel, chat_id, topic_id, text, now + 300))

    def _pending_send_matches(self, channel: str, chat_id: str, topic_id: str, text: str) -> bool:
        if len(text) < 100:
            return False
        now = time.monotonic()
        return any(
            ch == channel
            and chat == chat_id
            and (topic == topic_id or (bool(topic_id) and not topic))
            and expiry > now
            and text in full
            for ch, chat, topic, full, expiry in self._pending_sends
        )

    # -- bindings -------------------------------------------------------

    async def list_bindings(
        self, *, channel: str | None = None, agent_id: str | None = None
    ) -> list[dict[str, Any]]:
        """All bindings (API ``Binding`` shape plus chat, note and allowlist
        fields), optionally for one channel or agent."""
        async with self.db.transaction() as conn:
            rows = await store.list_bindings(conn, channel=channel, agent_id=agent_id)
            sessions = await store.binding_sessions(conn, [row["id"] for row in rows])
        return [store.binding_view(row, sessions.get(row["id"], ())) for row in rows]

    async def unbound_chats(self) -> list[dict[str, Any]]:
        """Chats messages came from without a binding, latest first (API
        ``UnboundChat``); a chat bound since is left out. Bind one with
        :meth:`create_binding` (its channel and chat id)."""
        async with self.db.transaction() as conn:
            rows = await store.unbound_chats(conn)
        return [store.unbound_view(row) for row in rows]

    async def owner_dm_chat(self, channel: str) -> str | None:
        """The owner's own DM chat with the bot on ``channel`` (the one they
        last wrote from), or ``None`` until they write to it there."""
        async with self.db.transaction() as conn:
            return await store.owner_dm_chat(conn, channel)

    async def chat_kind(self, channel: str, chat_id: str) -> str:
        """Routing-known ``group``/``dm`` identity of a chat, or ``''``."""
        async with self.db.transaction() as conn:
            return await store.known_chat_kind(conn, channel, chat_id)

    async def is_owner_dm_chat(self, channel: str, chat_id: str) -> bool:
        async with self.db.transaction() as conn:
            return await store.is_owner_dm_chat(conn, channel, chat_id)

    async def can_answer_group_ask(
        self, channel: str, chat_id: str, user_id: str, is_owner: bool
    ) -> bool:
        """The global owner identity plus an enabled binding for this group."""
        if not (is_owner and user_id):
            return False
        async with self.db.transaction() as conn:
            return await store.chat_binding(conn, channel, chat_id) is not None

    async def get_binding(self, binding_id: str) -> dict[str, Any]:
        """One binding; raises :class:`KeyError` when absent."""
        async with self.db.transaction() as conn:
            row = await store.get_binding(conn, binding_id)
            if row is None:
                raise KeyError(binding_id)
            sessions = await store.binding_sessions(conn, [binding_id])
        return store.binding_view(row, sessions.get(binding_id, ()))

    async def create_binding(self, data: dict[str, Any]) -> dict[str, Any]:
        """Register a chat or a channel rule.

        ``match_type`` defaults to ``group`` with a ``chat_id`` and is one of
        owner_dm | group | allowlist_dms | owner_slash_ai | web; ``wake_mode``
        (``at|all`` or the API's ``mention|every_message``) defaults to ``at``
        for groups and ``all`` otherwise. Raises :class:`ValueError` on bad
        input or an unknown agent.
        """
        channel = str(data.get("channel") or "")
        chat_id = str(data.get("chat_id") or "")
        match_type = str(data.get("match_type") or ("group" if chat_id else ""))
        if not channel:
            raise ValueError("a binding needs a channel")
        if match_type not in store.MATCH_TYPES:
            raise ValueError(f"unknown match_type {match_type!r}")
        if match_type == "group" and not chat_id:
            raise ValueError("a group binding needs a chat_id")
        agent_id = str(data.get("agent_id") or "")
        await self._check_agent(agent_id)
        note = str(data.get("group_note") or "")
        row = {
            "id": f"bind-{uuid.uuid4().hex[:12]}",
            "channel": channel,
            "chat_id": chat_id,
            "chat_title": str(data.get("chat_title") or ""),
            "match_type": match_type,
            "match_label": str(data.get("match") or ""),
            "agent_id": agent_id,
            "wake_mode": store.db_wake_mode(data.get("wake_mode"), match_type=match_type),
            "group_note": note,
            "note_version": 1 if note.strip() else 0,
            "allowlist": [str(x) for x in data.get("allowlist") or ()],
            "enabled": bool(data.get("enabled", True)),
        }
        async with self.db.transaction() as conn:
            created = await store.insert_binding(conn, row)
            view = store.binding_view(created)
            await self._publish(conn, BINDINGS_TOPIC, "upsert", view)
        return view

    async def update_binding(self, binding_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Change a binding's agent, wake mode, note, title, allowlist or
        enabled flag; a note change bumps ``note_version``. Raises
        :class:`KeyError` when absent and :class:`ValueError` on bad input."""
        async with self.db.transaction() as conn:
            row = await store.get_binding(conn, binding_id)
            if row is None:
                raise KeyError(binding_id)
            sets: dict[str, Any] = {}
            if changes.get("agent_id") is not None and changes["agent_id"] != row["agent_id"]:
                await self._check_agent(str(changes["agent_id"]))
                sets["agent_id"] = str(changes["agent_id"])
            if "wake_mode" in changes:
                sets["wake_mode"] = store.db_wake_mode(
                    changes["wake_mode"], match_type=row["match_type"]
                )
            if "match" in changes:
                sets["match_label"] = str(changes["match"] or "")
            if "chat_title" in changes:
                sets["chat_title"] = str(changes["chat_title"] or "")
            if "allowlist" in changes:
                sets["allowlist"] = [str(x) for x in changes["allowlist"] or ()]
            if "enabled" in changes:
                sets["enabled"] = bool(changes["enabled"])
            if "group_note" in changes and (changes["group_note"] or "") != row["group_note"]:
                sets["group_note"] = str(changes["group_note"] or "")
                sets["note_version"] = row["note_version"] + 1
            if sets:
                row = await store.update_binding(conn, binding_id, sets)
            sessions = await store.binding_sessions(conn, [binding_id])
            view = store.binding_view(row, sessions.get(binding_id, ()))
            if sets:
                await self._publish(conn, BINDINGS_TOPIC, "upsert", view)
        return view

    async def upsert_binding(self, binding: dict[str, Any]) -> dict[str, Any]:
        """Update by ``id``, else by (channel, chat_id, match_type), else create."""
        if binding.get("id"):
            return await self.update_binding(str(binding["id"]), binding)
        existing = await self._find_binding(
            str(binding.get("channel") or ""),
            str(binding.get("chat_id") or ""),
            str(binding.get("match_type") or ("group" if binding.get("chat_id") else "")),
        )
        if existing is not None:
            return await self.update_binding(existing["id"], binding)
        return await self.create_binding(binding)

    async def delete_binding(self, binding_id: str) -> None:
        """Remove a binding; raises :class:`KeyError` when absent."""
        async with self.db.transaction() as conn:
            if not await store.delete_binding(conn, binding_id):
                raise KeyError(binding_id)
            await self._publish(conn, BINDINGS_TOPIC, "remove", {"id": binding_id})

    async def start(self) -> None:
        """Mark outsider conversations and resume interrupted inbound delivery.

        Recovery waits for the noeta host to finish starting. Only messages
        marked ``delivering`` are resumed; ordinary group ``buffered`` rows
        still wait for their next wake as designed.
        """
        async with self.db.transaction() as conn:
            ids = await store.outsider_conversation_ids(conn)
        self.noeta_host.mark_outsider(*ids)
        self._recovery_task = asyncio.create_task(self._recover_when_host_ready())

    async def _recover_when_host_ready(self) -> None:
        try:
            while self.noeta_host.app is None:
                await asyncio.sleep(0.1)
            await self.recover_inbound()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("routing: inbound startup reconciliation failed")

    async def recover_inbound(self) -> int:
        """Finish deliveries interrupted between the inbox send and DB commit."""
        async with self.db.transaction() as conn:
            rows = await store.delivering(conn)
        for row in rows:
            try:
                await self._recover_stored(row)
            except Exception:
                log.exception("routing: recovering inbound message %s failed", row["seq"])
        if rows:
            log.info("routing: resumed %d interrupted inbound message(s)", len(rows))
        return len(rows)

    async def _recover_stored(self, stored: store.Row) -> None:
        async with self._lock(str(stored["conversation_id"])):
            await self._recover_stored_locked(stored)

    async def _recover_stored_locked(self, stored: store.Row) -> None:
        conv_id = str(stored["conversation_id"])
        async with self.db.transaction() as conn:
            current = await store.find_message(
                conn, stored["channel"], stored["chat_id"], stored["message_id"]
            )
            if current is None or current["status"] != "delivering":
                return
            conv = await store.get_conversation(conn, conv_id)
        if conv is None:
            return
        msg = InboundMessage(
            channel=current["channel"],
            chat_id=current["chat_id"],
            chat_title=conv["chat_title"],
            chat_kind=conv["chat_kind"],
            sender_id=current["sender_id"],
            sender_name=current["sender_name"],
            is_owner=current["is_owner"],
            text=current["text"],
            message_id=current["message_id"],
            reply_to_id=current["reply_to_id"],
            topic_id=current["topic_id"],
        )
        route = _Route(
            agent_id=conv["agent_id"],
            place_kind=conv["place_kind"],
            binding=None,
            wakes=True,
            text=current["text"],
        )
        if conv["place_kind"] == "owner_dm":
            await self._deliver_owner_dm(conv, msg, route, current)
        elif await self._mid_turn(conv):
            await self._deliver_injection(conv, msg, route, current)
        elif current["asked"]:
            await self._deliver_wake(conv, msg, route, current)
        else:
            async with self.db.transaction() as conn:
                await store.mark_messages(conn, [current["seq"]], "buffered", None)

    def is_outsider(self, task: Any) -> bool:
        """Whether a task runs in an outsider conversation (a chat with
        people other than the owner, or an agent-to-agent conversation one
        led to): ``task`` is a tool's ``ToolContext``, a noeta
        ``TaskState``/``TaskView``, or a conversation or root task id. Such
        a task's shell is sandboxed, its file writes fenced, protected
        agent-file edits become asks and bindings cannot change; every other
        conversation (the owner's DMs and the web, the owner-only
        agent-to-agent ones, jobs and schedules) has the owner's own reach."""
        return self.noeta_host.is_outsider(task)

    async def _publish(self, conn: Any, topic: str, op: str, data: Any) -> None:
        if self.live is not None:
            await self.live.publish(conn, topic, op, data)

    async def resolve(self, msg: InboundMessage) -> dict[str, Any] | None:
        """Where ``msg`` would go, without delivering: ``agent_id``,
        ``conversation_id``, ``binding_id``, ``place_kind`` and ``wakes``;
        ``None`` when it is ignored (Decision 14)."""
        async with self.db.transaction() as conn:
            route = await self._route(conn, msg)
        if route is None:
            return None
        return {
            "agent_id": route.agent_id,
            "conversation_id": self._place_id(route, msg),
            "binding_id": route.binding["id"] if route.binding else None,
            "place_kind": route.place_kind,
            "wakes": route.wakes,
        }

    # -- ChannelHost surface (prakta_sdk.channels.ChannelHost) ----------

    async def inbound(self, msg: InboundMessage) -> bool:
        """Route one normalized platform message; True when it calls a Bot.

        Ignored when unbound (Decision 14), a repeat, or an echo of our own
        send. A waking message is delivered with the group background since
        the last wake; a non-waking one is injected into a running turn or
        buffered for the next wake.
        """
        msg = msg if msg.message_id else replace(msg, message_id=f"local-{uuid.uuid4().hex}")
        async with self.db.transaction() as conn:
            if await self._echo(conn, msg):
                return False
        for handler in list(self._inbound_handlers):
            if await handler(msg):
                return False
        async with self.db.transaction() as conn:
            route = await self._route(conn, msg)
            await self._record_unbound(conn, msg, route)
            if route is None:
                log.info(
                    "routing: ignored %s message in unbound chat %s from %s",
                    msg.channel,
                    msg.chat_id,
                    "owner" if msg.is_owner else "a stranger",
                )
                return False
            conv = await self._ensure_place(conn, route, msg)
        asked = route.place_kind == "owner_dm" or route.wakes
        channel = self._channels.get(msg.channel)
        sender = channel and channel.sender
        # Kept before anything is waited for: its channel does not send it again
        # after a stop. One that calls a Bot is found by the recovery at a start,
        # or by the channel's repeat.
        async with self.db.transaction() as conn:
            stored = await store.insert_message(
                conn,
                {
                    "channel": msg.channel,
                    "chat_id": msg.chat_id,
                    "message_id": msg.message_id,
                    "conversation_id": conv["id"],
                    "sender_id": msg.sender_id,
                    "sender_name": msg.sender_name,
                    "is_owner": msg.is_owner,
                    "text": before_files(msg, sender, route.text),
                    "reply_to_id": msg.reply_to_id,
                    "quoted_text": msg.quoted_text,
                    "topic_id": msg.topic_id,
                    "sent_at": msg.at,
                    "status": "delivering" if asked else "buffered",
                    "asked": asked,
                },
            )
        async with self._lock(conv["id"]):
            if stored is None:
                async with self.db.transaction() as conn:
                    first = await store.find_message(conn, msg.channel, msg.chat_id, msg.message_id)
                if first is not None and first["status"] == "delivering":
                    await self._recover_stored_locked(first)
                log.info("routing: repeated %s message %s dropped", msg.channel, msg.message_id)
                return False
            text = await with_files(conv["id"], msg, sender, route.text)
            async with self.db.transaction() as conn:
                conv = await store.get_conversation(conn, conv["id"]) or conv
            mid_turn = not asked and await self._mid_turn(conv)
            async with self.db.transaction() as conn:
                now = await store.find_message(conn, msg.channel, msg.chat_id, msg.message_id)
                # The recovery at a start, or a message that woke the Bot, was faster.
                taken = now is None or now["status"] != stored["status"]
                if not taken and (msg.files or mid_turn):
                    status = "delivering" if asked or mid_turn else "buffered"
                    await store.set_message(conn, stored["seq"], text=text, status=status)
            route, stored = replace(route, text=text), {**stored, "text": text}
            if taken:
                log.info("routing: %s message %s went along", msg.channel, msg.message_id)
            elif route.place_kind == "owner_dm":
                await self._deliver_owner_dm(conv, msg, route, stored)
            elif route.wakes:
                await self._deliver_wake(conv, msg, route, stored)
            elif mid_turn:
                await self._deliver_injection(conv, msg, route, stored)
        if route.place_kind == "chat" and not msg.is_owner:
            for listener in self._chat_listeners:
                listener(conv["id"], msg.sender_id)
        return asked

    async def send(self, msg: OutboundMessage) -> str:
        """Send through the channel registered as ``msg.channel``; returns
        the platform message id."""
        return await self._send(msg, conversation_id="", origin="direct", source_key=None)

    async def settings(self, channel: str) -> dict[str, Any]:
        """The resolved setting values of the plugin bringing ``channel``
        (the bundled web channel has none)."""
        if channel == WEB_CHANNEL:
            return {}
        settings = await self.plugins.settings(self._plugins.get(channel, channel))
        values = settings.get("values") if isinstance(settings.get("values"), dict) else None
        return dict(values) if values is not None else dict(settings)

    async def secret(self, key: str) -> str:
        """A secret for a channel plugin: ``"<plugin>:<key>"``, or a bare key
        for the channel active in this context (:meth:`channel_scope`)."""
        plugin, sep, name = key.partition(":")
        if not sep:
            plugin, name = _active_channel.get(), key
        if not plugin:
            raise KeyError(f"no active channel for secret {key!r}; use '<plugin>:<key>'")
        return await self.plugins.secret(self._plugins.get(plugin, plugin), name)

    @contextlib.contextmanager
    def channel_scope(self, channel: str) -> Iterator[None]:
        """Mark ``channel`` active for bare-key :meth:`secret` calls made in
        this context (e.g. around a channel plugin's ``run``)."""
        token = _active_channel.set(channel)
        try:
            yield
        finally:
            _active_channel.reset(token)

    # -- the bundled web channel ----------------------------------------

    async def owner_dm(self, agent_id: str | None = None) -> dict[str, Any]:
        """The agent's owner DM (the web shares it with every channel's owner
        DM), created when the owner has not written yet, so a schedule can
        target it before the first message."""
        agent = agent_id or self.fallback_agent
        await self._check_agent(agent)
        async with self.db.transaction() as conn:
            conv = await store.ensure_conversation(conn, agent_id=agent, place_kind="owner_dm")
        return await self.conversation(str(conv["id"]))

    async def owner_message(
        self,
        text: str,
        *,
        agent_id: str | None = None,
        conversation_id: str | None = None,
        message_id: str = "",
        note: str = "",
    ) -> Delivery:
        """The owner typed ``text`` in the web shell.

        It goes to ``conversation_id`` when given (a side note in any
        conversation), else to the agent's owner DM, which the web shares
        with every channel's owner DM. The owner is the speaker; nothing is
        posted outside for the turn it wakes. ``note`` goes along for the Bot
        alone. A repeated ``message_id`` returns the first delivery.
        """
        async with self.db.transaction() as conn:
            if conversation_id:
                conv = await self._conversation(conn, conversation_id)
            else:
                agent = agent_id or self.fallback_agent
                await self._check_agent(agent)
                conv = await store.ensure_conversation(conn, agent_id=agent, place_kind="owner_dm")
        message_id = message_id or f"web-{uuid.uuid4().hex}"
        async with self._lock(conv["id"]):
            async with self.db.transaction() as conn:
                stored = await store.insert_message(
                    conn,
                    {
                        "channel": WEB_CHANNEL,
                        "chat_id": conv["id"],
                        "message_id": message_id,
                        "conversation_id": conv["id"],
                        "sender_id": "owner",
                        "sender_name": "",
                        "is_owner": True,
                        "text": text,
                        "reply_to_id": "",
                        "quoted_text": "",
                        "topic_id": "",
                        "sent_at": "",
                        "status": "buffered",
                    },
                )
                if stored is None:
                    first = await store.find_message(conn, WEB_CHANNEL, conv["id"], message_id)
                    if first is not None and first["delivery_id"] is not None:
                        return await self._delivery_by_id(conn, first["delivery_id"])
                    raise ValueError(f"web message {message_id} is already being delivered")
                conv = await store.get_conversation(conn, conv["id"]) or conv
            return await self._put(
                conv,
                framing.owner_via(text, channel=WEB_CHANNEL),
                Cause("owner", ref=f"{WEB_CHANNEL}:{message_id}"),
                speaker=_owner(),
                via=WEB_CHANNEL,
                message_seqs=[stored["seq"]],
                note=note,
            )

    async def pick_model(
        self, conversation_id: str, *, model: str | None = None, effort: str | None = None
    ) -> None:
        """Run a conversation on ``model`` and ``effort`` from its next
        message; empty follows its Bot, ``None`` keeps what it has."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            picked = {
                "model": conv["model"] if model is None else model,
                "effort": conv["effort"] if effort is None else effort,
            }
            await store.set_conversation(conn, conv["id"], **picked)
        if conv["current_task_id"]:
            row = await self.noeta_host.task_row(conv["current_task_id"])
            if row.status != "ended":
                await self.noeta_host.pick_model(conv["current_task_id"], **picked)

    async def open_task(
        self, agent_id: str, title: str, *, model: str = "", effort: str = ""
    ) -> dict[str, Any]:
        """A task's own conversation, empty; the first message goes in with
        :meth:`owner_message` or :meth:`deliver`."""
        await self._check_agent(agent_id)
        async with self.db.transaction() as conn:
            conv = await store.ensure_conversation(
                conn,
                agent_id=agent_id,
                place_kind="task",
                channel=WEB_CHANNEL,
                chat_id=uuid.uuid4().hex[:12],
                chat_title=title,
                chat_kind="dm",
            )
            if model or effort:
                await store.set_conversation(conn, conv["id"], model=model, effort=effort)
        return await self.conversation(conv["id"])

    async def setup_conversation(self, name: str, title: str) -> dict[str, Any]:
        """The main agent's conversation about setting up one thing, named
        ``<kind>:<id>``; created on first use."""
        async with self.db.transaction() as conn:
            conv = await store.ensure_conversation(
                conn,
                agent_id=FALLBACK_AGENT,
                place_kind="setup",
                channel=WEB_CHANNEL,
                chat_id=name,
                chat_title=title,
            )
        return store.conversation_view(conv)

    async def rename(self, conversation_id: str, title: str) -> None:
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            await store.set_conversation(conn, conv["id"], chat_title=title)

    async def hand_over(self, conversation_id: str, agent_id: str) -> Delivery:
        """Give a conversation to another agent, which goes on at once with
        everything said so far; a turn still running is stopped."""
        await self._check_agent(agent_id)
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
        before = str(conv["agent_id"])
        if before == agent_id:
            raise ValueError(f"{agent_id} already has this conversation")
        async with self._lock(conv["id"]):
            if conv["current_task_id"]:
                await self._end_segment(conv["current_task_id"])
            async with self.db.transaction() as conn:
                await store.set_conversation(conn, conv["id"], agent_id=agent_id)
                conv = await self._conversation(conn, conversation_id)
            return await self._put(
                conv,
                framing.task_handed_over(from_agent=before),
                Cause("task", ref=before, metadata={"what": "handed_over"}),
                speaker=_owner(),
            )

    def paused(self, agent_id: str) -> bool:
        """Whether the owner has a Bot take no new work: messages of others
        wait as background for its next turn, and nothing scheduled runs."""
        return self.agents.paused(agent_id)

    async def give_up_agent(self, agent_id: str) -> None:
        """An agent is about to be deleted: the fallback agent answers in its
        chats from now on, and what it is in the middle of ends. Its
        conversations stay as they are, to be read."""
        async with self.db.transaction() as conn:
            bindings = await store.list_bindings(conn, agent_id=agent_id)
            conversations = await store.list_conversations(conn, agent_id=agent_id)
        for binding in bindings:
            await self.update_binding(binding["id"], {"agent_id": self.fallback_agent})
        for conv in conversations:
            async with self._lock(conv["id"]):
                if await self._mid_turn(conv):
                    await self._end_segment(conv["current_task_id"], "the Bot was deleted")

    async def _end_segment(self, task_id: str, reason: str = "handed over") -> None:
        if (await self.noeta_host.task_row(task_id)).status == "ended":
            return
        await self.noeta_host.cancel(task_id, reason)
        async with asyncio.timeout(END_TIMEOUT):
            while (await self.noeta_host.task_row(task_id)).status != "ended":
                await asyncio.sleep(0.05)

    async def asked_from(self, conversation_id: str) -> dict[str, Any]:
        """How to answer whoever wrote last in a conversation; passed to
        :meth:`deliver` later, the turn it wakes answers there."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            asked = await store.last_asked(conn, conv["id"])
        if asked is None:
            return {}
        return {key: asked[key] for key in ("reply_target", "answer_to", "hop") if asked[key]}

    async def note(
        self, conversation_id: str, text: str, *, conn: AsyncConnection[Any] | None = None
    ) -> None:
        """Tell a conversation something with its next message, without
        waking it; with ``conn``, as part of the caller's transaction."""
        if conn is None:
            async with self.db.transaction() as conn:
                await self.note(conversation_id, text, conn=conn)
            return
        conv = await self._conversation(conn, conversation_id)
        await store.add_note(conn, conv["id"], text)

    # -- deliveries for other blocks ------------------------------------

    async def deliver(
        self,
        conversation_id: str,
        text: str,
        cause: Cause,
        *,
        speaker: dict[str, Any] | None = None,
        answer: Mapping[str, Any] | None = None,
        note: str = "",
        once: str = "",
        afresh: bool = False,
    ) -> Delivery:
        """Put ``text`` into a conversation (a session id or one of its noeta
        task ids) and record ``cause``; mid-turn it joins the running turn.
        Nothing is posted outside for a turn this wakes, unless ``answer``
        (from :meth:`asked_from`) says where. ``note`` goes along for the Bot
        alone. Repeated with the same ``once``, the Bot reads it one time.
        ``afresh``: between turns, and with nothing to come back, the Bot goes
        on without what was said before; the conversation still shows it."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
        async with self._lock(conv["id"]):
            return await self._put(
                conv,
                text,
                cause,
                speaker=speaker or self._default_speaker(cause),
                note=note,
                once=once,
                afresh=afresh,
                **(answer or {}),
            )

    async def deliver_report(self, conversation_id: str, text: str, cause: Cause) -> Delivery:
        """A worker's hand-back into the conversation that started it
        (``cause`` normally ``Cause("worker_session", <session id>)``)."""
        said = framing.worker_report(text, worker_id=cause.ref)
        return await self.deliver(conversation_id, said, cause)

    async def delivered_cause_refs(
        self, cause_kind: str, refs: Sequence[str], *, conversation_id: str = ""
    ) -> set[str]:
        """Cause refs with a committed delivery (idempotency check for
        reconciliation that must not re-wake a conversation)."""
        if not refs:
            return set()
        async with self.db.connection() as conn:
            return await store.delivered_refs(conn, cause_kind, refs, conversation_id)

    async def deliver_answer(self, conversation_id: str, text: str, *, ask_id: str) -> Delivery:
        """The owner's answer to an ask, delivered as a message."""
        return await self.deliver(
            conversation_id, text, Cause("ask_answer", ref=ask_id), speaker=_owner()
        )

    async def deliver_scheduled(
        self,
        *,
        schedule_id: str,
        agent_id: str,
        text: str,
        session_id: str = "",
        title: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        """A schedule's message to ``agent_id``: into ``session_id`` when
        given, else into the schedule's own job conversation, where each run
        starts afresh; the turn cause is ``schedule`` with the schedule id,
        ``note`` is for the Bot alone.
        An owner DM target (``dm-<agent>``) is created when the owner has not
        written there yet."""
        if session_id:
            await self._ensure_owner_dm(session_id)
            conversation_id = session_id
        else:
            job = await self.job_conversation(agent_id, f"schedule-{schedule_id}", title=title)
            conversation_id = job["id"]
        cause = Cause("schedule", ref=schedule_id)
        delivery = await self.deliver(
            conversation_id, text, cause, note=note, afresh=not session_id
        )
        return {"session_id": conversation_id, "delivery_id": delivery.id}

    async def agent_message(
        self,
        *,
        from_conversation: str,
        to_agent: str,
        text: str,
        hop: int = 1,
        outsider: bool = False,
    ) -> Delivery:
        """Deliver a "tell agent" message into ``to_agent``'s conversation
        with the sender. Each pair has an owner-only conversation and an
        outsider one; the message goes to the outsider one when ``outsider``
        or when ``from_conversation`` is itself an outsider conversation.
        The turn it wakes returns its answer to ``from_conversation``;
        ``hop`` counts the exchange's messages."""
        async with self.db.transaction() as conn:
            source = await self._conversation(conn, from_conversation)
            from_agent = source["agent_id"]
            if to_agent == from_agent:
                raise ValueError("an agent cannot tell itself")
            await self._check_agent(to_agent)
            if self.paused(to_agent):
                raise ValueError(f"the owner has paused {to_agent}")
            outsider = outsider or store.is_outsider(source)
            conv = await store.ensure_conversation(
                conn, agent_id=to_agent, place_kind="agent", peer=from_agent, outsider=outsider
            )
        if outsider:
            self.noeta_host.mark_outsider(conv["id"])
        async with self._lock(conv["id"]):
            return await self._put(
                conv,
                framing.agent_request(from_agent=from_agent, text=text, hop=hop),
                Cause("agent_message", ref=source["id"], metadata={"hop": hop}),
                speaker={"kind": "agent", "id": from_agent},
                hop=hop,
                answer_to=source["id"],
            )

    async def post_to_chat(
        self,
        *,
        conversation_id: str,
        text: str,
        reply_to: str | None = None,
        mentions: Sequence[str] = (),
        source_key: str | None = None,
    ) -> str:
        """Post into the conversation's outside chat (for an owner DM: the
        channel chat the owner last wrote from). Returns the platform
        message id; raises :class:`LookupError` when there is no chat."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
        if conv["place_kind"] == "chat":
            channel, chat_id = conv["channel"], conv["chat_id"]
            topic_id = str(conv["topic_id"] or "")
        elif conv["place_kind"] == "owner_dm" and conv["last_channel"]:
            channel, chat_id = conv["last_channel"], conv["last_chat_id"]
            topic_id = str(conv["last_topic_id"] or "")
        else:
            raise LookupError(f"conversation {conv['id']} has no outside chat")
        msg = OutboundMessage(
            channel=channel,
            chat_id=chat_id,
            text=text,
            reply_to_id=reply_to,
            topic_id=topic_id or None,
            mention_ids=tuple(mentions),
        )
        return await self._send(
            msg, conversation_id=conv["id"], origin="tool", source_key=source_key
        )

    async def job_conversation(
        self, agent_id: str, name: str, *, title: str = ""
    ) -> dict[str, Any]:
        """The agent's conversation for a named job (e.g. a schedule),
        created on first use; deliver into it with :meth:`deliver`."""
        await self._check_agent(agent_id)
        async with self.db.transaction() as conn:
            row = await store.ensure_conversation(
                conn, agent_id=agent_id, place_kind="job", chat_id=name, chat_title=title
            )
        return store.conversation_view(row)

    # -- read side -------------------------------------------------------

    async def conversation(self, conversation_id: str) -> dict[str, Any]:
        """One conversation by session id or noeta task id; raises
        :class:`KeyError` when absent."""
        async with self.db.transaction() as conn:
            return store.conversation_view(await self._conversation(conn, conversation_id))

    async def conversations(self, *, agent_id: str | None = None) -> list[dict[str, Any]]:
        """Every routing conversation, optionally for one agent."""
        async with self.db.transaction() as conn:
            rows = await store.list_conversations(conn, agent_id=agent_id)
        return [store.conversation_view(row) for row in rows]

    async def chat_log(self, conversation_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """The end of an outside chat, oldest first: ``at``, ``who``,
        ``sender_id``, ``text``, ``asked`` (it called the Bot), ``bot``."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            log = await store.chat_log(conn, conv["id"], limit)
        return [{**line, "text": without_places(line["text"])} for line in log]

    async def askers(
        self,
        agent_id: str,
        *,
        since: datetime | None = None,
        query: str = "",
        before: datetime | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Who asked a Bot something in its chats, the latest first."""
        async with self.db.transaction() as conn:
            found = await store.askers(
                conn, agent_id, since=since, query=query.strip(), before=before, limit=limit
            )
        return [{**one, "question": without_places(one["question"])} for one in found]

    async def answering(self, conversation_ids: Iterable[str]) -> set[str]:
        """The conversations whose Bot is in the middle of a turn."""
        busy = set()
        async with self.db.transaction() as conn:
            rows = [await store.get_conversation(conn, one) for one in set(conversation_ids)]
        for row in rows:
            if row is not None and await self._mid_turn(row):
                busy.add(str(row["id"]))
        return busy

    async def notification_topic(
        self, conversation_id: str, channel: str, chat_id: str
    ) -> str | None:
        """Topic to use for a notification to ``(channel, chat_id)`` originating
        in this conversation.

        ``None`` means the conversation does not target that chat, so the
        caller must not infer a topic from it; ``""`` is a matching untopiced
        conversation. Unknown session ids (e.g. worker sessions) return None.
        """
        if not conversation_id:
            return None
        try:
            async with self.db.transaction() as conn:
                conv = await self._conversation(conn, conversation_id)
        except KeyError:
            return None
        if conv["place_kind"] == "chat":
            if conv["channel"] == channel and conv["chat_id"] == chat_id:
                return str(conv["topic_id"] or "")
        elif conv["place_kind"] == "owner_dm":
            if conv["last_channel"] == channel and conv["last_chat_id"] == chat_id:
                return str(conv["last_topic_id"] or "")
        return None

    async def deliveries(self, conversation_id: str) -> list[dict[str, Any]]:
        """What Prakta put into a conversation, in order, with speaker, via,
        cause and the noeta (task id, inbox seq) it landed at."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            return await store.deliveries(conn, conv["id"])

    async def sends(self, conversation_id: str) -> list[dict[str, Any]]:
        """What was posted to outside chats from a conversation, in order."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
            return await store.sends(conn, conv["id"])

    # -- channels --------------------------------------------------------

    async def register_channel(
        self,
        channel: str,
        sender: Any,
        *,
        owner_account: bool | None = None,
        reply_to: bool | None = None,
        mentions: bool | None = None,
        plugin: str | None = None,
    ) -> None:
        """Register a running channel's sender: a :class:`prakta_sdk.Channel`
        (its ``send`` and feature flags are used) or an async callable.
        Unset flags come from the sender's attributes; an owner-account
        channel defaults to a name ending in ``_own``. ``plugin`` names the
        plugin bringing it when that differs from the channel id (its
        settings and secrets are the plugin's)."""
        self._add_channel(
            channel, sender, owner_account=owner_account, reply_to=reply_to, mentions=mentions
        )
        if plugin:
            self._plugins[channel] = plugin

    async def unregister_channel(self, channel: str) -> None:
        """Drop a channel sender and its plugin ownership (a disabled
        plugin's). Channels registered without a plugin are left alone by
        the composition root's diff."""
        self._channels.pop(channel, None)
        self._plugins.pop(channel, None)

    def agent_tools_extension(self) -> RoutingExtension:
        """The noeta Extension giving agents "tell another agent", "post to
        this chat" and "change a binding" and sending chat-woken replies;
        registered with the noeta host by the composition root."""
        return RoutingExtension(self)

    @property
    def has_channel(self) -> bool:
        """Whether any chat outside Prakta is connected."""
        return bool(self._channels)

    async def active_channels(self) -> Sequence[str]:
        """Channel ids with a registered sender (the web channel included)."""
        return sorted(self._channels)

    # -- internals ---------------------------------------------------------

    def _add_channel(
        self,
        channel: str,
        sender: Any,
        *,
        owner_account: bool | None = None,
        reply_to: bool | None = None,
        mentions: bool | None = None,
    ) -> None:
        send = getattr(sender, "send", sender)
        if not callable(send):
            raise TypeError(f"channel {channel!r}: sender has no send")
        self._channels[channel] = _Channel(
            name=channel,
            sender=sender,
            send=cast(SendFn, send),
            owner_account=bool(
                getattr(sender, "owner_account", False) or channel.endswith("_own")
                if owner_account is None
                else owner_account
            ),
            reply_to=bool(
                getattr(sender, "supports_reply_to", False) if reply_to is None else reply_to
            ),
            mentions=bool(
                getattr(sender, "supports_mentions", False) if mentions is None else mentions
            ),
        )

    def _owner_account(self, channel: str) -> bool:
        entry = self._channels.get(channel)
        return entry.owner_account if entry else channel.endswith("_own")

    def _lock(self, conversation_id: str) -> asyncio.Lock:
        # Weakly held: a lock lives while someone holds or awaits it, so the
        # table does not grow with every conversation ever seen.
        lock = self._locks.get(conversation_id)
        if lock is None:
            lock = self._locks[conversation_id] = asyncio.Lock()
        return lock

    async def _check_agent(self, agent_id: str) -> None:
        if not agent_id:
            raise ValueError("an agent id is required")
        try:
            await self.agents.get_agent(agent_id)
        except KeyError:
            raise ValueError(f"unknown agent {agent_id!r}") from None

    async def _find_binding(self, channel: str, chat_id: str, match_type: str) -> store.Row | None:
        async with self.db.transaction() as conn:
            rows = await store.list_bindings(conn, channel=channel)
        return next(
            (r for r in rows if r["chat_id"] == chat_id and r["match_type"] == match_type), None
        )

    async def _echo(self, conn: Any, msg: InboundMessage) -> bool:
        """An owner-account channel reports our own sends back as the owner's."""
        if not (msg.is_owner and self._owner_account(msg.channel)):
            return False
        if msg.text.rstrip().endswith(OWNER_ACCOUNT_SIGNATURE):
            return True
        if await store.sent_by_us(conn, msg.channel, msg.chat_id, msg.message_id, msg.topic_id):
            return True
        # Long sends are split into chunks; only the last carries the signature
        # and only the first platform id was historically stored. Recognise a
        # chunk as an exact slice of a recent full send (DB or in-flight).
        if await store.sent_chunk_matches(conn, msg.channel, msg.chat_id, msg.text, msg.topic_id):
            return True
        return self._pending_send_matches(msg.channel, msg.chat_id, msg.topic_id, msg.text)

    async def _route(self, conn: Any, msg: InboundMessage) -> _Route | None:
        owner_account = self._owner_account(msg.channel)
        group = msg.chat_kind == "group"
        slash_ai = msg.is_owner and owner_account and bool(_SLASH_AI.search(msg.text))
        text = _SLASH_AI.sub("", msg.text).strip() if slash_ai else msg.text

        binding = await store.chat_binding(conn, msg.channel, msg.chat_id)
        if binding is None and not group and (owner_account or not msg.is_owner):
            ids = [msg.chat_id] if msg.is_owner else [msg.sender_id, msg.chat_id]
            for candidate in ids:
                binding = binding or await store.allowlist_binding(conn, msg.channel, candidate)
        if binding is not None:
            if owner_account and msg.is_owner:
                wakes = slash_ai  # the owner's own words are context unless /ai
            else:
                paused = not msg.is_owner and self.paused(binding["agent_id"])
                wakes = not paused and await self._wakes(conn, binding, msg)
            return _Route(binding["agent_id"], "chat", binding, wakes, text)
        if owner_account:
            if not slash_ai:
                return None
            rule = await store.channel_binding(conn, msg.channel, "owner_slash_ai")
            agent = rule["agent_id"] if rule else self.fallback_agent
            return _Route(agent, "chat", rule, True, text)
        if msg.is_owner and not group:
            rule = await store.channel_binding(conn, msg.channel, "owner_dm")
            agent = rule["agent_id"] if rule else self.fallback_agent
            return _Route(agent, "owner_dm", rule, True, text)
        if msg.is_owner and (msg.mentions_bot or _SLASH_AI.search(msg.text)):
            # The owner called the assistant into a group with other people.
            text = _SLASH_AI.sub("", msg.text).strip() or msg.text
            return _Route(self.fallback_agent, "chat", None, True, text)
        return None

    async def _record_unbound(self, conn: Any, msg: InboundMessage, route: _Route | None) -> None:
        """Remember a chat a message came from without a chat binding (the
        owner's own DM with the bot is not one to bind)."""
        if route is not None and (
            route.place_kind == "owner_dm"
            or (route.binding is not None and route.binding["match_type"] != "owner_slash_ai")
        ):
            return
        await store.record_unbound(
            conn,
            {
                "channel": msg.channel,
                "chat_id": msg.chat_id,
                "chat_title": msg.chat_title,
                "chat_kind": "group" if msg.chat_kind == "group" else "dm",
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "is_owner": msg.is_owner,
            },
        )

    async def _wakes(self, conn: Any, binding: store.Row, msg: InboundMessage) -> bool:
        if binding["match_type"] != "group" or msg.chat_kind != "group":
            return True
        if binding["wake_mode"] == "all" or msg.mentions_bot:
            return True
        return bool(msg.reply_to_id) and await store.sent_by_us(
            conn, msg.channel, msg.chat_id, msg.reply_to_id, msg.topic_id
        )

    def _place_id(self, route: _Route, msg: InboundMessage) -> str:
        if route.place_kind == "owner_dm":
            return store.conversation_id(route.agent_id, "owner_dm", "", "", "")
        return store.conversation_id(
            route.agent_id, "chat", msg.channel, msg.chat_id, "", topic_id=msg.topic_id
        )

    async def _ensure_place(self, conn: Any, route: _Route, msg: InboundMessage) -> store.Row:
        binding_id = route.binding["id"] if route.binding else None
        if route.place_kind == "owner_dm":
            return await store.ensure_conversation(
                conn, agent_id=route.agent_id, place_kind="owner_dm", binding_id=binding_id
            )
        title = msg.chat_title or (route.binding["chat_title"] if route.binding else "")
        row = await store.ensure_conversation(
            conn,
            agent_id=route.agent_id,
            place_kind="chat",
            channel=msg.channel,
            chat_id=msg.chat_id,
            chat_title=title,
            chat_kind="group" if msg.chat_kind == "group" else "dm",
            topic_id=msg.topic_id,
            binding_id=binding_id,
        )
        self.noeta_host.mark_outsider(row["id"])
        return row

    async def _ensure_owner_dm(self, conversation_id: str) -> None:
        agent = conversation_id.removeprefix("dm-")
        if agent == conversation_id:
            return
        if store.conversation_id(agent, "owner_dm", "", "", "") != conversation_id:
            return
        try:
            await self.agents.get_agent(agent)
        except KeyError:
            return
        async with self.db.transaction() as conn:
            await store.ensure_conversation(conn, agent_id=agent, place_kind="owner_dm")

    async def _conversation(self, conn: Any, ref: str) -> store.Row:
        row = await store.get_conversation(conn, ref)
        if row is None and (match := _CONTINUATION.match(ref)):
            row = await store.get_conversation(conn, match.group(1))
        if row is None:
            raise KeyError(f"unknown conversation {ref!r}")
        return row

    async def _conversation_of_task(self, task_id: str) -> store.Row:
        async with self.db.transaction() as conn:
            return await self._conversation(conn, task_id)

    @staticmethod
    def _default_speaker(cause: Cause) -> dict[str, Any]:
        kinds = {
            "worker_session": "worker",
            "agent_message": "agent",
            "schedule": "system",
            "task": "system",
            "channel_message": "person",
        }
        kind = kinds.get(cause.kind)
        return {"kind": kind, "id": cause.ref} if kind else _owner()

    async def in_turn(self, conversation_id: str) -> bool:
        """Whether the Bot of a conversation is in a turn there now."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
        return await self._mid_turn(conv)

    async def joined_turn(self, conversation_id: str) -> bool:
        """Whether the last message put into a conversation found its Bot in
        a turn."""
        async with self.db.transaction() as conn:
            last = await store.last_delivery(conn, conversation_id)
        return last is not None and bool(last["mid_turn"])

    async def stop_turn(self, conversation_id: str) -> bool:
        """Stop the turn a conversation's Bot is in and wait for its end; the
        next message goes on from there. Says whether it was in one."""
        async with self.db.transaction() as conn:
            conv = await self._conversation(conn, conversation_id)
        task_id = conv["current_task_id"]
        if not task_id or not await self._mid_turn(conv):
            return False
        async with asyncio.timeout(END_TIMEOUT):
            seen = (await self.noeta_host.task_row(task_id)).last_seq
            await self.noeta_host.cancel(task_id, "stopped by the owner", turn_only=True)
            # Not by the state alone: a message that came meanwhile starts the
            # next turn at once. Nor by the events alone: the turn may have
            # written its last one just before.
            while await self._mid_turn(conv):
                if any(map(_ends_turn, await self.noeta_host.events(task_id, seen))):
                    break
                await asyncio.sleep(0.05)
        return True

    async def _mid_turn(self, conv: store.Row) -> bool:
        """Whether the conversation's task is in a turn (running, about to
        run, or parked on an approval or a question)."""
        if not conv["current_task_id"]:
            return False
        row = await self.noeta_host.task_row(conv["current_task_id"])
        if row.status in ("ready", "running"):
            return True
        return row.status == "waiting" and row.waiting_on not in (None, "input")

    async def _awaits(self, conv: store.Row) -> bool:
        """Whether something set going since the conversation's task began
        still comes back to it."""
        row = await self.noeta_host.task_row(conv["current_task_id"])
        if row.owner:  # a command of it runs in the background
            return True
        since = datetime.fromtimestamp(row.created_at, UTC)
        return await self.things.awaits(conv["id"], since=since)

    def _note(self, conv: store.Row, binding: store.Row | None) -> tuple[str, int | None]:
        """The group note to give now (start or change) and its version."""
        if binding is None or binding["note_version"] <= conv["note_version_given"]:
            return "", None
        version = binding["note_version"]
        if not binding["group_note"].strip() and conv["note_version_given"] == 0:
            return "", version
        given = conv["note_version_given"] > 0
        return framing.note_block(binding["group_note"], version, had_note=given), version

    async def _quoted(
        self, conv: store.Row, msg: InboundMessage, shown: Sequence[store.Row]
    ) -> tuple[ChatLine | None, int | None]:
        """The message ``msg`` replies to when it is not among ``shown``,
        and its buffer seq when it was waiting in the buffer."""
        if not msg.reply_to_id or any(r["message_id"] == msg.reply_to_id for r in shown):
            return None, None
        async with self.db.transaction() as conn:
            row = await store.find_message(
                conn, msg.channel, msg.chat_id, msg.reply_to_id, conversation_id=conv["id"]
            )
            if row is not None:
                seq = row["seq"] if row["status"] == "buffered" else None
                return _line(row), seq
            sent = [
                s
                for s in await store.sends(conn, conv["id"])
                if s["platform_message_id"] == msg.reply_to_id
            ]
        if sent:
            line = ChatLine(
                msg.reply_to_id,
                conv["agent_id"],
                conv["agent_id"],
                sent[-1]["text"],
                topic_id=str(conv["topic_id"] or ""),
            )
            return line, None
        if msg.quoted_text:
            return ChatLine(msg.reply_to_id, "", "", msg.quoted_text, topic_id=msg.topic_id), None
        return None, None

    async def _deliver_wake(
        self, conv: store.Row, msg: InboundMessage, route: _Route, stored: store.Row
    ) -> Delivery:
        async with self.db.transaction() as conn:
            waiting = [
                r for r in await store.buffered(conn, conv["id"]) if r["seq"] < stored["seq"]
            ]
        shown = waiting[-BACKGROUND_CAP:]
        dropped = waiting[: len(waiting) - len(shown)]
        quoted, quoted_seq = await self._quoted(conv, msg, shown)
        note, version = self._note(conv, route.binding)
        text = framing.chat_wake(
            source=msg.channel,
            chat=conv["chat_title"] or msg.chat_title,
            group=conv["chat_kind"] == "group",
            background=[_line(r) for r in shown],
            omitted=len(dropped) - (1 if quoted_seq is not None else 0),
            waking=_line(stored),
            quoted=quoted,
            note=note,
        )
        group = conv["chat_kind"] == "group"
        delivered = [r["seq"] for r in shown] + [stored["seq"]]
        if quoted_seq is not None:
            delivered.append(quoted_seq)
        return await self._put(
            conv,
            text,
            self._chat_cause(msg, included=len(shown)),
            speaker=_speaker_for(msg),
            via=msg.channel,
            reply_target={
                "channel": msg.channel,
                "chat_id": msg.chat_id,
                "topic_id": msg.topic_id,
                "reply_to_id": msg.message_id if group else "",
            },
            message_seqs=delivered,
            skipped_seqs=[r["seq"] for r in dropped if r["seq"] != quoted_seq],
            note_version=version,
        )

    async def _deliver_injection(
        self, conv: store.Row, msg: InboundMessage, route: _Route, stored: store.Row
    ) -> Delivery:
        note, version = self._note(conv, route.binding)
        text = framing.chat_injection(
            source=msg.channel,
            chat=conv["chat_title"] or msg.chat_title,
            line=_line(stored),
            note=note,
        )
        return await self._put(
            conv,
            text,
            self._chat_cause(msg),
            speaker=_speaker_for(msg),
            via=msg.channel,
            message_seqs=[stored["seq"]],
            note_version=version,
        )

    async def _deliver_owner_dm(
        self, conv: store.Row, msg: InboundMessage, route: _Route, stored: store.Row
    ) -> Delivery:
        return await self._put(
            conv,
            framing.owner_via(route.text, channel=msg.channel),
            self._chat_cause(msg),
            speaker=_owner(),
            via=msg.channel,
            reply_target={
                "channel": msg.channel,
                "chat_id": msg.chat_id,
                "topic_id": msg.topic_id,
                "reply_to_id": "",
            },
            message_seqs=[stored["seq"]],
        )

    @staticmethod
    def _chat_cause(msg: InboundMessage, **metadata: Any) -> Cause:
        return Cause(
            "owner" if msg.is_owner else "channel_message",
            ref=f"{msg.channel}:{msg.chat_id}:{msg.message_id}",
            metadata=metadata,
        )

    async def _current_task(self, conv: store.Row, *, afresh: bool = False) -> str:
        """The conversation's live noeta task, creating the first segment or
        a continuation (``<id>.<n>``) once the current one ended; ``afresh``,
        that one starts with nothing of it."""
        try:
            await self.agents.get_agent(conv["agent_id"])
        except KeyError:
            gone = f"the Bot of this conversation is gone: {conv['agent_id']}"
            raise ValueError(gone) from None
        config = {CONVERSATION_KEY: conv["id"], PLACE_KEY: conv["place_kind"]}
        config.update({k: conv[k] for k in ("model", "effort") if conv[k]})
        if not conv["current_task_id"]:
            task_id = conv["id"]
            await self.noeta_host.create_task(conv["agent_id"], task_id=task_id, config=config)
            segment = 1
        else:
            row = await self.noeta_host.task_row(conv["current_task_id"])
            if row.status != "ended":
                return conv["current_task_id"]
            segment = conv["segment"] + 1
            task_id = f"{conv['id']}.{segment}"
            await self.noeta_host.create_task(
                conv["agent_id"],
                task_id=task_id,
                # noeta's channel convention for a thread carried on.
                config=config if afresh else {**config, "continued_as": "resume"},
                history_from=None if afresh else conv["current_task_id"],
            )
        async with self.db.transaction() as conn:
            await store.set_conversation(conn, conv["id"], current_task_id=task_id, segment=segment)
        conv["current_task_id"], conv["segment"] = task_id, segment
        return task_id

    async def _put(
        self,
        conv: store.Row,
        text: str,
        cause: Cause,
        *,
        speaker: dict[str, Any],
        via: str = "",
        reply_target: dict[str, Any] | None = None,
        hop: int = 0,
        answer_to: str = "",
        message_seqs: Sequence[int] = (),
        skipped_seqs: Sequence[int] = (),
        note_version: int | None = None,
        note: str = "",
        once: str = "",
        afresh: bool = False,
    ) -> Delivery:
        """Send ``text`` into the conversation's inbox (``when="now"``),
        record the delivery and its turn cause. Callers hold the
        conversation lock, which the extension also takes to read the
        delivery back, so it is never read before it is written."""
        mid_turn = await self._mid_turn(conv)
        dedupe_key = once or None
        if message_seqs and cause.ref:
            dedupe_key = f"routing-message:{cause.ref}"
            async with self.db.transaction() as conn:
                previous = await store.delivery_by_ref(conn, cause.kind, cause.ref)
                if previous is not None:
                    await store.mark_messages(conn, message_seqs, "delivered", previous["id"])
                    return await self._delivery_by_id(conn, previous["id"])
        async with self.db.transaction() as conn:
            notes = await store.notes(conn, conv["id"])
        told = [*(n["text"] for n in notes), *([note] if note else [])]
        afresh = afresh and not mid_turn and bool(conv["current_task_id"])
        # What comes back has to find the run that waits for it.
        afresh = afresh and not await self._awaits(conv)
        if afresh:
            await self._end_segment(conv["current_task_id"], "the next run starts afresh")
            told.append(framing.earlier_runs(conv["id"]))
        while True:
            task_id = await self._current_task(conv, afresh=afresh)
            seq = await self.noeta_host.send(
                task_id,
                framing.with_notes(text, told),
                when="now",
                dedupe_key=dedupe_key,
            )
            row = await self.noeta_host.task_row(task_id)
            # A message that landed after its task ended goes to the next segment.
            if row.status != "ended" or row.inbox_read_seq >= seq:
                break
        sets: dict[str, Any] = {}
        if note_version is not None:
            sets["note_version_given"] = note_version
        if reply_target is not None and conv["place_kind"] == "owner_dm":
            sets["last_channel"] = reply_target["channel"]
            sets["last_chat_id"] = reply_target["chat_id"]
            sets["last_topic_id"] = reply_target.get("topic_id") or ""
        async with self.db.transaction() as conn:
            delivery_id = await store.insert_delivery(
                conn,
                {
                    "conversation_id": conv["id"],
                    "task_id": task_id,
                    "inbox_seq": seq,
                    "cause_kind": cause.kind,
                    "ref": cause.ref,
                    "mid_turn": mid_turn,
                    "speaker": speaker,
                    "via": via,
                    "reply_target": reply_target,
                    "hop": hop,
                    "answer_to": answer_to,
                    "text": text,
                    "metadata": cause.metadata,
                },
            )
            await store.drop_notes(conn, [n["id"] for n in notes])
            await store.mark_messages(conn, message_seqs, "delivered", delivery_id)
            await store.mark_messages(conn, skipped_seqs, "skipped", None)
            if sets:
                await store.set_conversation(conn, conv["id"], **sets)
        try:
            await self.things.record_cause(
                session_id=conv["id"],
                cause_kind=cause.kind,
                ref=cause.ref,
                task_id=task_id,
                task=conv["place_kind"] == "task",
                metadata={
                    **cause.metadata,
                    "inbox_seq": seq,
                    "delivery_id": delivery_id,
                    "mid_turn": mid_turn,
                },
            )
        except Exception:
            log.exception("routing: recording the turn cause for %s failed", conv["id"])
        return Delivery(
            id=delivery_id,
            conversation_id=conv["id"],
            task_id=task_id,
            inbox_seq=seq,
            cause_kind=cause.kind,
            ref=cause.ref,
            mid_turn=mid_turn,
            text=text,
        )

    async def _delivery_by_id(self, conn: Any, delivery_id: int) -> Delivery:
        row = await store.delivery_by_id(conn, delivery_id)
        if row is None:
            raise KeyError(f"unknown delivery {delivery_id}")
        return Delivery(
            id=row["id"],
            conversation_id=row["conversation_id"],
            task_id=row["task_id"],
            inbox_seq=row["inbox_seq"],
            cause_kind=row["cause_kind"],
            ref=row["ref"],
            mid_turn=row["mid_turn"],
            text=row["text"],
        )

    async def _delivery_at(
        self, conversation_id: str, task_id: str, inbox_seq: int
    ) -> store.Row | None:
        """For the extension: the delivery at (task, inbox seq), read under
        the conversation lock so an in-flight delivery is complete first."""
        async with self._lock(conversation_id):
            async with self.db.transaction() as conn:
                return await store.delivery_at(conn, task_id, inbox_seq)

    async def _send(
        self,
        msg: OutboundMessage,
        *,
        conversation_id: str,
        origin: str,
        source_key: str | None,
    ) -> str:
        entry = self._channels.get(msg.channel)
        if entry is None:
            raise LookupError(f"channel {msg.channel!r} is not running")
        if source_key is not None:
            async with self.db.transaction() as conn:
                if await store.send_done(conn, source_key):
                    return ""
        text = msg.text
        if entry.owner_account and not text.rstrip().endswith(OWNER_ACCOUNT_SIGNATURE):
            text = f"{text.rstrip()}\n\n{OWNER_ACCOUNT_SIGNATURE}"
        msg = replace(
            msg,
            text=text,
            reply_to_id=msg.reply_to_id if entry.reply_to else None,
            mention_ids=msg.mention_ids if entry.mentions else (),
        )
        self._remember_send_text(msg.channel, msg.chat_id, msg.topic_id or "", msg.text)
        with self.channel_scope(entry.name):
            platform_result = await entry.send(msg)
        if isinstance(platform_result, (list, tuple)):
            platform_ids = [str(pid) for pid in platform_result if pid]
        else:
            platform_ids = [str(platform_result)] if platform_result else []
        platform_id = ",".join(platform_ids)
        async with self.db.transaction() as conn:
            await store.insert_send(
                conn,
                {
                    "conversation_id": conversation_id,
                    "channel": msg.channel,
                    "chat_id": msg.chat_id,
                    "topic_id": msg.topic_id or "",
                    "reply_to_id": msg.reply_to_id or "",
                    "mention_ids": msg.mention_ids,
                    "text": msg.text,
                    "origin": origin,
                    "as_owner_account": entry.owner_account,
                    "platform_message_id": platform_id,
                    "source_key": source_key,
                },
            )
        return platform_ids[0] if platform_ids else ""

    async def _send_reply(
        self, conversation_id: str, target: dict[str, Any], text: str, *, source_key: str
    ) -> None:
        """For the extension: what the agent said in a chat-woken turn."""
        await self._send(
            OutboundMessage(
                channel=target["channel"],
                chat_id=target["chat_id"],
                text=text,
                reply_to_id=target.get("reply_to_id") or None,
                topic_id=target.get("topic_id") or None,
            ),
            conversation_id=conversation_id,
            origin="reply",
            source_key=source_key,
        )

    async def _return_answer(
        self, *, from_conversation: str, to_conversation: str, text: str, hop: int
    ) -> None:
        """For the extension: a "tell agent" turn's answer, back into the
        asking conversation. An answer never asks for an answer back."""
        async with self.db.transaction() as conn:
            source = await self._conversation(conn, from_conversation)
            conv = await self._conversation(conn, to_conversation)
        async with self._lock(conv["id"]):
            await self._put(
                conv,
                framing.agent_answer(from_agent=source["agent_id"], text=text),
                Cause("agent_message", ref=source["id"], metadata={"hop": hop, "answer": True}),
                speaker={"kind": "agent", "id": source["agent_id"]},
                hop=hop,
            )
