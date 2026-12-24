"""The ``asks`` block: noeta pending tree, worker asks, model failures."""

# ruff: noqa: RUF001
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, time
from typing import Any

from prakta import Facade
from prakta.db import Database
from prakta.live import Live
from prakta.noeta_host import NoetaHost, PendingRequest, TurnEnd
from prakta.routing import Routing
from prakta.things import Things
from prakta.workers import Workers
from prakta_sdk import CallbackResult, InboundMessage, OutboundMessage

from . import store
from .extension import AsksExtension
from .values import (
    ACTION_OPTIONS,
    ACTION_SOURCES,
    AGENT_ASK,
    APPROVAL_LABELS,
    FILE_CHANGE,
    SOURCE_VIEW,
    answer_message,
    approves,
    call_summary,
    classify_failure,
    failure_ask_id,
    failure_wording,
    noeta_ask_id,
    worker_ask_id,
)

log = logging.getLogger("prakta.asks")

#: Applies an approved action ask's stored spec; returns the message for the
#: asking conversation ('' or None: nothing to tell).
ActionApplier = Callable[[dict[str, Any]], Awaitable[str | None]]

#: noeta roots whose pending requests are looked at on a full sync.
SUMMARY_LIMIT = 200
#: Events read back from a turn's end to find why it failed.
FAILURE_LOOKBACK = 40
WEB_CHANNEL = "web"
#: When notices wait for the morning, on the owner's clock.
QUIET_HOURS = {"on": True, "from": "23:00", "to": "08:00"}
QUIET_CHECK = 60.0

#: ``1``, ``a-<id> 2`` or ``/ask a-<id>:2``. Numbers are displayed 1-based;
#: conversion to the stored zero-based option index happens in one place.
_NUMBER_ANSWER = re.compile(
    r"^(?:(?:/ask|ask)\s+)?"
    r"(?:(?P<ask>a-[A-Za-z0-9_-]+)(?:\s+|:))?"
    r"(?P<number>\d+)$"
)


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def _encode_quote(quote: dict[str, Any] | str | None) -> str:
    """The ``quote`` column is text: structured quotes are JSON, plain
    worker quotes stay literal."""
    if isinstance(quote, dict):
        return json.dumps(
            {"from": str(quote.get("from") or ""), "text": str(quote.get("text") or "")},
            ensure_ascii=False,
        )
    return str(quote or "")


def _decode_quote(value: Any) -> dict[str, str] | None:
    if not value:
        return None
    if isinstance(value, dict):
        return {"from": str(value.get("from") or ""), "text": str(value.get("text") or "")}
    text = str(value)
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return {"from": "", "text": text}
    if isinstance(parsed, dict) and isinstance(parsed.get("text"), str):
        return {"from": str(parsed.get("from") or ""), "text": parsed["text"]}
    return {"from": "", "text": text}


def _worker_event(record: dict[str, Any]) -> tuple[int, str, dict[str, Any]]:
    """``(seq, type, payload)`` of a stored worker event, as a
    ``WorkerEventRecord`` (``event``) or a raw row (``type``/``payload``)."""
    event = record.get("event")
    if isinstance(event, dict):
        return int(record.get("seq") or 0), str(event.get("type") or ""), event
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
    return int(record.get("seq") or 0), str(record.get("type") or ""), dict(payload or {})


class Asks(Facade):
    """One list of everything waiting on the owner (Decision 24).

    Sources, merged into the ``asks`` table:

    * an agent's ``ask_owner`` (or rewritten ``AskUserQuestion``) call,
      recorded as it runs; the task never waits on it;
    * noeta ``pending_tree`` of every live conversation root (approvals, and
      questions a task parked on anyway);
    * unanswered ``asked`` events a worker session puts to the owner
      (:meth:`Workers.ask_audience`: those of sessions the owner started,
      and permission prompts of sessions an outsider conversation started;
      the rest ask the agent that started the worker, and reach the owner
      only when that agent asks);
    * model-call failures the owner must act on (auth expired, quota until
      a time), from turn ends and failed worker sessions;
    * action asks: something an agent wanted done that needs the owner's
      approval (:meth:`create_action_ask`); approving runs the applier
      registered for that action on the stored spec.

    An answer from any surface is claimed once, then goes into the agent's
    conversation as a message (turn cause ``ask_answer``, waking it), to
    noeta ``answer`` or to ``workers.answer``; ``asks`` publishes the
    removal so every place clears. A new ask is sent once to
    the owner's chosen channel (``asks_notified`` remembers it).
    """

    dependencies = (Database, NoetaHost, Workers, Routing, Live, Things)

    def __init__(
        self,
        db: Database,
        noeta_host: NoetaHost,
        workers: Workers,
        routing: Routing,
        live: Live | None,
        things: Things,
    ) -> None:
        self.db = db
        self.noeta_host = noeta_host
        self.workers = workers
        self.routing = routing
        self.live = live
        self.things = things
        self._sync_lock = asyncio.Lock()
        self._started = False
        #: Action -> what applies its approved asks; installed by app.py, as the
        #: blocks doing the actions (agents, workers) are not dependencies.
        self._appliers: dict[str, ActionApplier] = {}
        #: The owner's clock; app.py installs one that knows their time zone.
        self.clock: Callable[[], datetime] = datetime.now
        #: The keys of a plugin's settings a question may ask to fill in, or
        #: ``ValueError``; app.py installs the plugins block's.
        self.check_fields: Callable[[str, Sequence[str]], list[str]] = lambda _plugin, keys: [*keys]
        self._morning: asyncio.Task[None] | None = None
        self.routing.register_callback_handler(self.handle_callback)
        self.routing.register_inbound_handler(self.handle_text)

    def register_action_applier(self, action: str, applier: ActionApplier) -> None:
        """Apply approved asks of ``action`` with ``applier(spec)``."""
        self._appliers[action] = applier

    def agent_tools_extension(self) -> AsksExtension:
        """The noeta Extension with ``ask_owner``; registered with the noeta
        host by the composition root."""
        return AsksExtension(self)

    # -- lifecycle -----------------------------------------------------------

    async def start(self) -> None:
        """Hook turn ends (model failures, pending requests) and serve the
        ``asks`` live snapshot."""
        if self._started:
            return
        self._started = True
        self.noeta_host.register_turn_end(self._on_turn_end)
        if self.live is not None:
            self.live.register_snapshot("asks", self._snapshot)
        await self.reconcile_thing_asks()
        self._morning = asyncio.create_task(self._send_held())

    async def stop(self) -> None:
        if self._morning is not None:
            self._morning.cancel()
            await asyncio.gather(self._morning, return_exceptions=True)
            self._morning = None

    async def reconcile_thing_asks(self) -> int:
        """Close thing-side ask markers left open by a crash mid-answer.

        Each block reads its own table; the intersection goes through the
        things facade so table ownership stays one block per table.
        """
        async with self.db.connection() as conn:
            answered = set(await store.answered_ids(conn))
        open_markers = set(await self.things.open_ask_ids())
        stale = answered & open_markers
        for ask_id in stale:
            with contextlib.suppress(Exception):
                await self.things.close_ask(ask_id)
        if stale:
            log.info("asks: closed %d stale thing ask marker(s)", len(stale))
        return len(stale)

    async def handle_callback(self, event: Any) -> CallbackResult:
        """Answer an ask from a channel inline-button press.

        Callback data is ``ask:<ask_id>:<option_index>`` (zero-based, within
        every channel's callback-data limit). A stored notification must bind
        the ask, channel, chat and provider message. Legacy buttons without a
        binding work only in a verified owner DM; group callbacks fail closed.
        """
        data = str(getattr(event, "data", "") or "")
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != "ask":
            return CallbackResult()
        ask_id, index_raw = parts[1], parts[2]
        try:
            index = int(index_raw)
        except ValueError:
            return CallbackResult(handled=True, ok=False, toast="回答无效。")

        channel = str(getattr(event, "channel", "") or "")
        chat_id = str(getattr(event, "chat_id", "") or "")
        user_id = str(getattr(event, "user_id", "") or "")
        message_id = str(getattr(event, "message_id", "") or "")
        topic_id = str(getattr(event, "topic_id", "") or "")
        event_kind = str(getattr(event, "chat_kind", "") or "")
        is_owner = bool(getattr(event, "is_owner", False))
        async with self.db.transaction() as conn:
            binding = await store.notification(conn, ask_id, channel)
            known_kind = await self.routing.chat_kind(channel, chat_id)
        kind = (
            "group" if "group" in (event_kind, known_kind) else (binding or {}).get("chat_kind", "")
        )

        if binding is not None:
            problem = self._binding_problem(
                binding,
                ask_id=ask_id,
                channel=channel,
                chat_id=chat_id,
                message_id=message_id,
                topic_id=topic_id,
            )
            if problem:
                return CallbackResult(handled=True, ok=False, toast=problem)
        elif kind == "group" or not chat_id:
            return CallbackResult(
                handled=True,
                ok=False,
                toast="该按钮已失效。",
            )

        if kind == "group":
            allowed = await self.routing.can_answer_group_ask(channel, chat_id, user_id, is_owner)
            if not allowed:
                return CallbackResult(
                    handled=True,
                    ok=False,
                    toast="只有绑定群里的主人可以回答审批。",
                )
        elif not await self._verified_owner_dm(channel, chat_id, binding):
            return CallbackResult(
                handled=True,
                ok=False,
                toast="该按钮仅在主人的私聊中可用。",
            )

        try:
            view = await self.answer(
                ask_id,
                picked_index=index,
                via=f"{channel}-button",
                answerer={"kind": "owner", "id": user_id or "owner", "name": user_id or "owner"},
            )
        except (KeyError, ValueError) as exc:
            return CallbackResult(
                handled=True, ok=False, toast=self._answer_problem(exc, index + 1)
            )
        except Exception:
            log.exception("asks: callback answer %s failed", ask_id)
            return CallbackResult(
                handled=True,
                ok=False,
                toast="回答发送失败，该事项仍待确认，请重试。",
            )
        answer = view.get("answer") or {}
        text = str(answer.get("text") or "")
        return CallbackResult(
            handled=True,
            ok=True,
            toast=f"已回答：{text}"[:200] if text else "已记录回答。",
            clear=True,
        )

    @staticmethod
    def _answer_problem(exc: Exception, number: int) -> str:
        """Why a channel answer was refused, for the owner (``answer`` raises
        English for the API); ``number`` is the option as the owner saw it."""
        if isinstance(exc, KeyError):
            return "该事项不存在。"
        if str(exc).startswith("no option"):
            return f"没有第 {number} 个选项。"
        log.warning("asks: channel answer refused: %s", exc)
        return "回答失败，该事项仍待确认，请重试。"

    @staticmethod
    def _binding_problem(
        binding: dict[str, Any],
        *,
        ask_id: str,
        channel: str,
        chat_id: str,
        message_id: str,
        topic_id: str,
    ) -> str:
        if (
            binding["ask_id"] != ask_id
            or binding["channel"] != channel
            or binding["chat_id"] != chat_id
        ):
            return "该按钮不属于此聊天或此事项。"
        if message_id and binding["message_id"] and message_id != binding["message_id"]:
            return "该按钮属于另一条通知。"
        if topic_id and binding["topic_id"] and topic_id != binding["topic_id"]:
            return "该按钮属于另一个话题。"
        if binding.get("chat_kind") == "group" and not (
            message_id and binding["message_id"] == message_id
        ):
            return "无法确认该群通知。"
        return ""

    async def _verified_owner_dm(
        self, channel: str, chat_id: str, binding: dict[str, Any] | None
    ) -> bool:
        if binding is not None and binding.get("chat_kind") == "owner_dm":
            return True
        if binding is not None:
            # A newly stored notification with unknown chat kind must not be
            # downgraded to an owner-DM legacy callback.
            return False
        if await self.routing.is_owner_dm_chat(channel, chat_id):
            return True
        target = await self.notify_target()
        return target["channel"] == channel and target["chat_id"] == chat_id

    async def handle_text(self, msg: InboundMessage) -> bool:
        """Consume a numbered/reply-to ask answer; False for ordinary chat.

        Bare numbers are guessed at only when this owner DM has exactly one
        open bound notification. Group answers must reply to that exact
        notification; explicit ask ids remove ambiguity in DMs. A number that
        replies to any other message stays ordinary chat.
        """
        match = _NUMBER_ANSWER.match(msg.text.strip())
        if match is None or not msg.is_owner:
            return False
        try:
            return await self._answer_from_text(msg, match)
        except Exception:
            # Never let a recognised answer fall through as ordinary agent
            # conversation when settlement or feedback fails unexpectedly.
            log.exception("asks: text answer from %s/%s failed", msg.channel, msg.chat_id)
            await self._answer_notice(msg, "回答失败，该事项仍待确认，请重试。")
            return True

    async def _answer_from_text(self, msg: InboundMessage, match: re.Match[str]) -> bool:
        number = int(match.group("number"))
        explicit_id = match.group("ask") or ""
        async with self.db.transaction() as conn:
            open_chat = await store.open_notifications_for_chat(conn, msg.channel, msg.chat_id)
            replied = await store.notification_for_message(
                conn, msg.channel, msg.chat_id, msg.reply_to_id
            )
            explicit = (
                await store.notification(conn, explicit_id, msg.channel) if explicit_id else None
            )
        known_kind = await self.routing.chat_kind(msg.channel, msg.chat_id)
        group = msg.chat_kind == "group" or known_kind == "group"
        if replied is None and group and msg.topic_id and msg.topic_id != msg.reply_to_id:
            # Feishu collapses a reply to the thread root into ``root_id`` /
            # ``topic_id`` and leaves ``parent_id == root_id``; that root is
            # still the bound notification message.
            async with self.db.transaction() as conn:
                replied = await store.notification_for_message(
                    conn, msg.channel, msg.chat_id, msg.topic_id
                )
        if msg.reply_to_id and replied is None and not explicit_id:
            # A number replying to any other message (often the agent's own
            # numbered list) is conversation about that message.
            return False

        if explicit_id and explicit is None and not group:
            # Old notifications have no provider-message binding. The explicit
            # ask id still has to be used from the verified owner DM.
            if not await self._verified_owner_dm(msg.channel, msg.chat_id, None):
                await self._answer_notice(msg, "该事项未通知到此私聊。")
                return True
        elif explicit_id and explicit is None:
            await self._answer_notice(msg, "该事项未通知到此群。")
            return True

        if explicit is not None and explicit["chat_id"] != msg.chat_id:
            await self._answer_notice(msg, "该事项属于另一个聊天。")
            return True
        if group and (
            replied is None or (explicit is not None and replied["ask_id"] != explicit_id)
        ):
            if open_chat or explicit_id:
                await self._answer_notice(msg, "群聊中请回复对应的通知并输入序号。")
                return True
            return False

        if replied is not None:
            ask_id = replied["ask_id"]
        elif explicit_id:
            ask_id = explicit_id
        else:
            if not group and not await self._verified_owner_dm(msg.channel, msg.chat_id, None):
                return False
            candidates = open_chat
            if not candidates:
                return False
            if len(candidates) != 1:
                await self._answer_notice(
                    msg,
                    "有多个待确认事项，请回复对应的通知，或发送“<ask id> <序号>”。",
                )
                return True
            ask_id = candidates[0]["ask_id"]

        if group and not await self.routing.can_answer_group_ask(
            msg.channel, msg.chat_id, msg.sender_id, msg.is_owner
        ):
            await self._answer_notice(msg, "只有绑定群里的主人可以回答审批。")
            return True

        if number < 1:
            await self._answer_notice(msg, "序号从 1 开始。")
            return True
        try:
            view = await self.answer(
                ask_id,
                picked_index=number - 1,
                via=f"{msg.channel}-text",
                answerer={
                    "kind": "owner",
                    "id": msg.sender_id or "owner",
                    "name": msg.sender_name or msg.sender_id or "owner",
                },
            )
        except (KeyError, ValueError) as exc:
            await self._answer_notice(msg, self._answer_problem(exc, number))
            return True
        answer = view.get("answer") or {}
        text = str(answer.get("text") or "")
        await self._answer_notice(msg, f"已回答：{text}" if text else "已记录回答。")
        return True

    async def _answer_notice(self, msg: InboundMessage, text: str) -> None:
        with contextlib.suppress(Exception):
            await self.routing.send(
                OutboundMessage(
                    channel=msg.channel,
                    chat_id=msg.chat_id,
                    text=text,
                    reply_to_id=msg.message_id or None,
                    topic_id=msg.topic_id or None,
                )
            )

    async def _snapshot(self, topic: str) -> dict[str, Any]:
        return {"items": await self.list_open()}

    async def _on_turn_end(self, turn: TurnEnd) -> None:
        try:
            await self.sync_noeta_tree(turn.root_id)
            await self._noeta_failure(turn.task_id, turn.root_id)
            await self.flush_notifications()
        except Exception:
            log.exception("asks: turn end of %s", turn.task_id)

    # -- sync ----------------------------------------------------------------

    async def sync(self) -> list[dict[str, Any]]:
        """Merge every source into the table; returns the open asks."""
        async with self._sync_lock:
            roots: set[str] = set()
            if self.noeta_host.app is not None:
                for summary in await self.noeta_host.summaries(SUMMARY_LIMIT):
                    if summary.status == "waiting" and summary.waiting_on not in (None, "input"):
                        roots.add(summary.task_id)
            async with self.db.transaction() as conn:
                roots.update(await store.open_roots(conn))
            for root in sorted(roots):
                await self._sync_root(root)
            await self._sync_workers()
        await self.flush_notifications()
        return await self.list_open()

    async def sync_noeta_tree(self, root_task_id: str) -> list[dict[str, Any]]:
        """Read ``pending_tree`` for a noeta root: new requests become asks,
        vanished ones expire. Returns the root's open asks."""
        async with self._sync_lock:
            await self._sync_root(root_task_id)
        async with self.db.transaction() as conn:
            rows = await store.listing(conn, root_task_id=root_task_id)
        return await self._views(rows)

    async def _sync_root(self, root: str) -> None:
        try:
            pending = await self.noeta_host.pending_tree(root)
            position = (await self.noeta_host.task_row(root)).last_seq
        except (KeyError, RuntimeError):
            pending, position = [], 0
        session_id = await self._conversation_of(root)
        seen = set()
        for item in pending:
            ask_id = noeta_ask_id(item.task_id, item.request_id)
            seen.add(ask_id)
            await self._insert(await self._noeta_row(ask_id, root, session_id, item, position))
        async with self.db.transaction() as conn:
            rows = await store.listing(conn, root_task_id=root, source="noeta")
        for row in rows:
            if row["id"] not in seen:
                await self.expire(row["id"])

    async def _conversation_of(self, task_id: str) -> str:
        try:
            return str((await self.routing.conversation(task_id))["id"])
        except (KeyError, LookupError):
            return task_id

    async def _ask_details(self, task_id: str, request_id: str) -> dict[str, Any]:
        """The ``ask_details`` record an ``ask_owner`` call made when it
        still parked the task (rewritten to ``AskUserQuestion``), under its
        call id; such a question can still be open after an upgrade."""
        try:
            events = await self.noeta_host.events(task_id)
        except KeyError:
            return {}
        for event in events:
            data = event.data
            if not (
                event.type == "ExtensionRecorded"
                and data.get("extension") == "asks"
                and data.get("kind") == "ask_details"
            ):
                continue
            payload = data.get("data") or {}
            if isinstance(payload, dict) and payload.get("call_id") == request_id:
                return payload
        return {}

    async def _noeta_row(
        self, ask_id: str, root: str, session_id: str, item: PendingRequest, position: int
    ) -> dict[str, Any]:
        details = await self._ask_details(item.task_id, item.request_id)
        if item.kind == "approval":
            call = call_summary(item.tool, item.input)
            options = [
                {"label": APPROVAL_LABELS.get(c["id"], c["label"]), "id": c["id"]}
                for c in item.choices
            ]
            question = f"**{item.title}**" + (f"\n\n{item.prompt}" if item.prompt else "")
            facts = [{"label": "问题", "text": item.prompt or item.title}]
            if call and call != item.title:
                facts.append({"label": "操作", "text": call})
            facts.append({"label": "影响", "text": "允许后继续执行；不允许则改用其他方式或停止"})
            kind, allow_text = "permission", True
            title = item.title
        else:
            questions = [q for q in item.detail.get("questions") or [] if isinstance(q, dict)]
            first = questions[0] if questions else {}
            question = "\n\n".join(str(q.get("question") or "") for q in questions) or item.title
            options = [
                {"label": str(o.get("label")), "description": o.get("description") or None}
                for o in first.get("options") or []
                if isinstance(o, dict)
            ]
            facts, kind, allow_text = list(details.get("facts") or []), "question", True
            title = str(first.get("header") or item.title)
        quote = details.get("quote") if item.kind != "approval" else None
        if not isinstance(quote, dict):
            quote = None
        return {
            "id": ask_id,
            "session_id": session_id,
            "session_kind": "conversation",
            "kind": kind,
            "source": "noeta",
            "task_id": item.task_id,
            "request_id": item.request_id,
            "root_task_id": root,
            "title": title,
            "question": question,
            "facts": facts,
            "options": options,
            "free_text_allowed": allow_text,
            "draft": str(details.get("draft") or "") if details.get("draft") else "",
            "quote": _encode_quote(quote),
            "extra_actions": list(details.get("extra_actions") or []),
            "detail": {"kind": item.kind, **item.detail, "choices": list(item.choices)},
            "position": position,
        }

    async def _sync_workers(self) -> None:
        try:
            sessions = await self.workers.list_sessions()
        except NotImplementedError:
            return
        for session in sessions:
            await self._sync_worker(session)

    async def sync_worker(self, session: dict[str, Any]) -> None:
        """Merge one worker session's asks and failure (its stored row)."""
        async with self._sync_lock:
            await self._sync_worker(session)

    async def _sync_worker(self, session: dict[str, Any]) -> None:
        run_id = str(session.get("run_id") or "")
        session_id = str(session.get("id") or "")
        state = str(session.get("state") or "")
        if not run_id:
            return
        seen: set[str] = set()
        if state == "waiting":
            events = await self.workers.events(run_id)
            for record in events:
                seq, kind, payload = _worker_event(record)
                if kind != "asked" or self.workers.ask_audience(session, payload) != "owner":
                    continue
                ask_id = worker_ask_id(run_id, str(payload.get("ask_id") or seq))
                seen.add(ask_id)
                await self._insert(self._worker_row(ask_id, session_id, run_id, seq, payload))
        async with self.db.transaction() as conn:
            rows = await store.listing(conn, run_id=run_id, source="worker")
        for row in rows:
            if row["id"] not in seen:
                await self.expire(row["id"])
        failure = session.get("failure")
        if (
            state == "failed"
            and failure in ("auth_expired", "quota")
            and not session.get("conversation_id")
        ):
            if await self._open_failure_for_session(session_id, str(failure)):
                return
            resets_at = ""
            if failure == "quota":
                for record in reversed(await self.workers.events(run_id)):
                    _, kind, payload = _worker_event(record)
                    if kind == "ended":
                        resets_at = str((payload.get("quota") or {}).get("resets_at") or "")
                        break
            await self.create_model_failure_ask(
                session_id=session_id,
                model=self.workers.title_of(str(session.get("worker") or "")),
                failure=str(failure),
                message=str(session.get("message") or ""),
                session_kind="worker",
                run_id=run_id,
                resets_at=resets_at,
            )

    def _worker_row(
        self, ask_id: str, session_id: str, run_id: str, seq: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        questions = [q for q in payload.get("questions") or [] if isinstance(q, dict)]
        first = questions[0] if questions else {}
        if payload.get("kind") == "permission":
            call = call_summary(str(payload.get("tool_name") or ""), payload.get("arg") or {})
            title = str(payload.get("title") or call or "需要确认")
            question = f"**{title}**"
            options = [{"label": "允许"}, {"label": "不允许"}]
            facts = [{"label": "问题", "text": title}]
            if call and call != title:
                facts.append({"label": "操作", "text": call})
            kind = "permission"
        else:
            title = str(payload.get("title") or first.get("header") or first.get("question") or "")
            question = "\n\n".join(str(q.get("question") or "") for q in questions) or title
            options = [
                {"label": str(o.get("label")), "description": o.get("description") or None}
                for o in first.get("options") or []
                if isinstance(o, dict)
            ]
            facts, kind = [], "question"
        return {
            "id": ask_id,
            "session_id": session_id,
            "session_kind": "worker",
            "kind": kind,
            "source": "worker",
            "run_id": run_id,
            "request_id": f"{run_id}:{payload.get('ask_id') or seq}",
            "title": title,
            "question": question,
            "facts": facts,
            "options": options,
            "free_text_allowed": True,
            "detail": payload,
            "position": seq,
        }

    async def _noeta_failure(self, task_id: str, root_id: str) -> None:
        try:
            last = (await self.noeta_host.task_row(task_id)).last_seq
        except KeyError:
            return
        events = await self.noeta_host.events(task_id, max(0, last - FAILURE_LOOKBACK))
        for event in reversed(events):
            data = event.data
            if event.type == "InputTaken":
                return
            if not (
                event.type == "ExtensionRecorded"
                and data.get("extension") == "core"
                and data.get("kind") == "turn_failed"
            ):
                continue
            record = data.get("data") or {}
            message = f"{record.get('reason') or ''}: {record.get('detail') or ''}".strip(": ")
            failure = classify_failure(message)
            if failure is None:
                return
            conversation_id = await self._conversation_of(root_id)
            if failure == "no_model" and await self._open_failure("no_model"):
                # One cause for every conversation: one ask until it is answered.
                return
            if failure in ("auth_expired", "quota") and await self._open_failure_for_session(
                conversation_id, failure
            ):
                # Repeated failing turns while one ask is open must not stack asks.
                return
            model = ""
            for earlier in reversed(events):
                if earlier.type == "ModelCalled":
                    model = str(earlier.data.get("model") or "")
                    break
            await self.create_model_failure_ask(
                session_id=conversation_id,
                model=model,
                failure=failure,
                message=message,
                key=f"{task_id}:{event.seq}",
                position=event.seq,
                task_id=task_id,
            )
            return

    async def _open_failure(self, failure: str) -> bool:
        async with self.db.transaction() as conn:
            rows = await store.listing(conn, source="model_failure")
        return any((row["failure"] or {}).get("kind") == failure for row in rows)

    async def _open_failure_for_session(self, session_id: str, failure: str) -> bool:
        if not session_id:
            return False
        async with self.db.connection() as conn:
            return await store.open_failure_for_session(conn, session_id, failure)

    # -- creating ------------------------------------------------------------

    async def ask_owner(
        self,
        *,
        task_id: str,
        root_id: str,
        call_id: str,
        question: str,
        options: Sequence[dict[str, Any]],
        header: str = "",
        facts: Sequence[dict[str, Any]] = (),
        draft: str = "",
        quote: dict[str, Any] | None = None,
        extra_actions: Sequence[dict[str, Any]] = (),
        urgent: bool = False,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record an agent's question to the owner (idempotent per call);
        the answer is delivered to its conversation as a message. An
        ``urgent`` one is sent in the quiet hours too. ``fields`` are settings
        of a plugin to fill in on the card (``{plugin_id, keys}``). Raises
        ``ValueError`` for an empty question."""
        if not question.strip():
            raise ValueError("the question is empty")
        try:
            position = (await self.noeta_host.task_row(root_id)).last_seq
        except KeyError:
            position = 0
        choices = [
            {"label": str(o.get("label") or ""), "description": o.get("description") or None}
            for o in options
        ]
        ask_id = noeta_ask_id(task_id, call_id)
        await self._insert(
            {
                "id": ask_id,
                "session_id": await self._conversation_of(root_id),
                "session_kind": "conversation",
                "kind": "question",
                "source": "agent",
                "task_id": task_id,
                "request_id": call_id,
                "root_task_id": root_id,
                "title": header,
                "question": question,
                "facts": [dict(f) for f in facts],
                "options": choices,
                "free_text_allowed": True,
                "draft": draft,
                "quote": _encode_quote(quote),
                "extra_actions": [dict(a) for a in extra_actions],
                "detail": {"kind": AGENT_ASK},
                "position": position,
                "urgent": urgent,
                "fields": fields,
            }
        )
        return await self.get(ask_id)

    async def create_worker_ask(
        self,
        *,
        run_id: str,
        ask_id: str,
        kind: str,
        title: str,
        question: str,
        options: Sequence[dict[str, str]],
        session_id: str = "",
        quote: str = "",
    ) -> dict[str, Any]:
        """Record a worker ``asked`` event as an ask (idempotent per
        ``(run_id, ask_id)``)."""
        row = self._worker_row(
            worker_ask_id(run_id, ask_id),
            session_id,
            run_id,
            0,
            {
                "ask_id": ask_id,
                "kind": kind,
                "title": title,
                "questions": [{"question": question, "options": list(options)}],
            },
        )
        row["quote"] = quote
        await self._insert(row)
        return await self.get(row["id"])

    async def create_model_failure_ask(
        self,
        *,
        session_id: str,
        model: str,
        failure: str,
        message: str,
        session_kind: str = "conversation",
        run_id: str = "",
        task_id: str = "",
        resets_at: str = "",
        key: str = "",
        position: int = 0,
    ) -> str:
        """Create a model-failure ask (no model, auth, quota); returns the
        ask id. Idempotent per session and ``key`` (default: the failure kind)."""
        if failure not in ("no_model", "auth_expired", "quota"):
            raise ValueError(f"not an owner-actionable failure: {failure!r}")
        words = failure_wording(failure, who=model or "模型", message=message, resets_at=resets_at)
        ask_id = failure_ask_id(session_id, key or f"{run_id}:{failure}")
        await self._insert(
            {
                "id": ask_id,
                "session_id": session_id,
                "session_kind": session_kind,
                "kind": "question",
                "source": "model_failure",
                "task_id": task_id,
                "run_id": run_id,
                "request_id": f"failure:{ask_id}",
                "title": words.title,
                "question": words.question,
                "facts": [{"label": k, "text": v} for k, v in words.facts],
                "options": [{"label": label} for label in words.options],
                "free_text_allowed": False,
                "failure": {
                    "kind": failure,
                    "model": model,
                    "message": message,
                    "resets_at": resets_at,
                },
                "detail": {},
                "position": position,
            }
        )
        return ask_id

    async def create_action_ask(
        self,
        *,
        action: str,
        spec: dict[str, Any],
        session_id: str,
        title: str,
        question: str,
        facts: Sequence[dict[str, Any]] = (),
        refusal: str = "",
        extra_actions: Sequence[dict[str, Any]] = (),
        task_id: str = "",
        root_task_id: str = "",
        ask_id: str = "",
    ) -> str:
        """Ask the owner to approve ``action``; returns the ask id. Approving
        (the first option, or typed text saying yes) runs the applier
        registered for ``action`` on ``spec`` as stored and delivers what it
        returns into the conversation ``session_id`` as the owner's answer;
        refusing delivers ``refusal`` (when given) with any typed reason."""
        ask_id = ask_id or f"a-act-{uuid.uuid4().hex[:12]}"
        position = 0
        if root_task_id:
            try:
                position = (await self.noeta_host.task_row(root_task_id)).last_seq
            except KeyError:
                position = 0
        await self._insert(
            {
                "id": ask_id,
                "session_id": session_id,
                "session_kind": "conversation",
                "kind": "question",
                "source": "action",
                "task_id": task_id,
                "root_task_id": root_task_id,
                "request_id": f"action:{ask_id}",
                "title": title,
                "question": question,
                "facts": [dict(f) for f in facts],
                "options": [{"label": label} for label in ACTION_OPTIONS],
                "free_text_allowed": True,
                "detail": {"kind": action, "spec": dict(spec), "refusal": refusal},
                "extra_actions": [dict(a) for a in extra_actions],
                "position": position,
            }
        )
        return ask_id

    async def create_agent_file_change_ask(
        self,
        *,
        agent_id: str,
        path: str,
        content: str,
        requested_by: str,
        task_id: str = "",
        session_id: str = "",
    ) -> str:
        """An outside-chat agent wants to change another agent's SOUL.md or
        USER.md (Decision 13): an action ask whose approval applies the
        staged content through the agents block."""
        digest = hashlib.sha1(f"{agent_id}:{path}:{content}".encode()).hexdigest()[:12]
        target = "USER.md" if path == "USER.md" else f"{path.split('/')[1]} 的 SOUL.md"
        return await self.create_action_ask(
            action=FILE_CHANGE,
            spec={"agent_id": agent_id, "path": path, "content": content},
            session_id=session_id or task_id or agent_id,
            task_id=task_id,
            title=f"{agent_id} 请求修改 {target}",
            question=(
                f"Bot {agent_id} 在群聊里请求修改 {path}。\n\n"
                "批准后该文件按提议内容提交；拒绝则不写入。"
            ),
            facts=[
                {"label": "文件", "text": path},
                {"label": "请求者", "text": requested_by or agent_id},
            ],
            ask_id=f"a-file-{digest}-{uuid.uuid4().hex[:8]}",
        )

    async def _insert(self, row: dict[str, Any]) -> None:
        async with self.db.transaction() as conn:
            created = await store.insert(conn, row)
        if created is None:
            return
        thing_id = await self.things.record_ask(
            created["id"],
            session_id=created["session_id"],
            kind=created["session_kind"],
            task_id=created["task_id"] or created["root_task_id"],
        )
        if thing_id:
            async with self.db.transaction() as conn:
                await store.update(conn, created["id"], thing_id=thing_id)
        view = await self.get(created["id"])
        await self._publish("upsert", view)
        await self._notify(view)

    # -- reading -------------------------------------------------------------

    async def list_open(
        self, *, session_id: str | None = None, thing_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Open asks (``Ask`` shape), optionally scoped to a session (its
        own or shown there) or a thing. The global overview lists newest
        first; scoped lookups keep log order."""
        async with self.db.transaction() as conn:
            rows = await store.listing(
                conn,
                session_id=session_id,
                thing_id=thing_id,
                newest_first=session_id is None and thing_id is None,
            )
        return await self._views(rows)

    async def list_asks(
        self,
        *,
        state: str | None = "open",
        session_id: str | None = None,
        thing_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Asks by API state (``open`` | ``answered``; None for all)."""
        status = {"open": "open", "answered": "answered"}.get(state or "")
        async with self.db.transaction() as conn:
            rows = await store.listing(
                conn,
                status=status,
                session_id=session_id,
                thing_id=thing_id,
                newest_first=session_id is None and thing_id is None,
            )
        return await self._views(rows)

    async def get(self, ask_id: str) -> dict[str, Any]:
        """One ask (``Ask`` shape); raises ``KeyError``."""
        async with self.db.transaction() as conn:
            row = await store.get(conn, ask_id)
        if row is None:
            raise KeyError(ask_id)
        return (await self._views([row]))[0]

    async def raw(self, ask_id: str) -> dict[str, Any]:
        """The stored row (engine ids, detail, position) for other blocks."""
        async with self.db.transaction() as conn:
            row = await store.get(conn, ask_id)
        if row is None:
            raise KeyError(ask_id)
        return row

    async def rows(self, *, session_id: str) -> list[dict[str, Any]]:
        """Every stored row of a session's asks, any status."""
        async with self.db.transaction() as conn:
            return await store.listing(conn, status=None, session_id=session_id)

    async def _views(self, rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        async with self.db.transaction() as conn:
            channels = await store.notified(conn, [row["id"] for row in rows])
        return [_view(row, channels.get(row["id"], [])) for row in rows]

    # -- answering -----------------------------------------------------------

    async def answer(
        self,
        ask_id: str,
        answer: str = "",
        *,
        picked_index: int | None = None,
        via: str = "web",
        answerer: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Answer with an option (``picked_index``) or free text and send it
        once to the agent's conversation, noeta or the worker run; publishes
        the removal on ``asks``.

        Answering an answered ask returns it without dispatching again.
        Raises ``KeyError`` (unknown), ``ValueError`` (bad option or text
        where none is allowed)."""
        row = await self.raw(ask_id)
        if row["status"] != "open":
            # The claim committed but the thing marker close may have been
            # interrupted; converge it instead of leaving the thing "waiting".
            with contextlib.suppress(Exception):
                await self.things.close_ask(ask_id)
            return await self.get(ask_id)
        options = list(row["options"] or [])
        if picked_index is not None:
            if not 0 <= picked_index < len(options):
                raise ValueError(f"no option {picked_index}")
            text = str(options[picked_index]["label"])
        else:
            text = answer.strip()
            if not text:
                raise ValueError("an answer needs an option or text")
            if not row["free_text_allowed"]:
                raise ValueError("this ask takes one of its options")
        by = answerer or {"kind": "owner", "id": "owner", "name": "你"}
        async with self.db.transaction() as conn:
            claimed = await store.claim(
                conn,
                ask_id,
                {
                    "answer": text,
                    "picked_index": picked_index,
                    "answered_by": by,
                    "answered_via": via,
                },
            )
        if claimed is None:
            return await self.get(ask_id)
        try:
            await self._dispatch(claimed, text, picked_index)
        except BaseException:
            async with self.db.transaction() as conn:
                await store.reopen(conn, ask_id)
            raise
        await self.things.close_ask(ask_id)
        view = await self.get(ask_id)
        await self._publish("remove", {"id": ask_id})
        return view

    async def of_worker(self, session_id: str) -> list[dict[str, Any]]:
        """What a worker session waits for, whoever answers it: ``id``,
        ``kind``, ``title``, ``question`` and ``options``."""
        return [view for view, _ in await self._worker_asks(session_id)]

    async def _worker_asks(self, session_id: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """:meth:`of_worker`'s items, each with the engine's own ask."""
        out: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for ask in await self.workers.open_asks(session_id):
            run_id, engine_id = str(ask["run_id"]), str(ask["ask_id"])
            ask_id = worker_ask_id(run_id, engine_id)
            row = self._worker_row(ask_id, session_id, run_id, 0, ask)
            view = {key: row[key] for key in ("id", "kind", "title", "question", "options")}
            out.append((view, ask))
        return out

    async def answer_worker(
        self,
        session_id: str,
        answer: str = "",
        *,
        picked_index: int | None = None,
        ask_id: str = "",
    ) -> dict[str, Any]:
        """Answer what a worker session waits for: its one open ask, or the
        one named by ``ask_id``. Returns the :meth:`of_worker` item.

        Raises ``LookupError`` when it is not waiting (or not for that one)
        and ``ValueError`` for an answer that does not fit."""
        found = [
            (view, ask)
            for view, ask in await self._worker_asks(session_id)
            if not ask_id or ask_id in (view["id"], ask["ask_id"])
        ]
        if not found:
            raise LookupError(f"{session_id} is not waiting for an answer")
        if len(found) > 1:
            each = "; ".join(f"{view['id']}: {view['title']}" for view, _ in found)
            raise ValueError(f"{session_id} waits for {len(found)} answers, name one: {each}")
        view, ask = found[0]
        text = answer.strip()
        if picked_index is not None:
            if not 0 <= picked_index < len(view["options"]):
                raise ValueError(f"no option {picked_index}")
            text = str(view["options"][picked_index]["label"])
        if view["kind"] == "permission":
            if picked_index is None and text.lower() not in ("allow", "deny"):
                raise ValueError("a permission is answered with allow or deny")
            allow = picked_index == 0 or text.lower() == "allow"
            picked_index, text = (0, "allow") if allow else (1, "deny")
        elif not text:
            raise ValueError("an answer needs an option or text")
        if ask["audience"] == "owner":
            await self.sync_worker(await self.workers.get_session(session_id))
            await self.answer(view["id"], text, picked_index=picked_index)
        else:
            await self.workers.answer(ask["run_id"], ask["ask_id"], text)
        return view

    async def _dispatch(self, row: dict[str, Any], text: str, picked: int | None) -> None:
        source = row["source"]
        detail = row["detail"] or {}
        if source in ACTION_SOURCES:
            await self._apply_action(row, text, picked)
            return
        if source == "model_failure":
            await self._retry_model_failure(row, picked)
            return
        if source == "agent":
            message = answer_message(row["question"], text, str(row.get("draft") or ""))
            try:
                await self.routing.deliver_answer(row["session_id"], message, ask_id=row["id"])
            except KeyError:
                # Asked from a task outside any conversation.
                await self.noeta_host.send(
                    row["root_task_id"] or row["task_id"], message, when="now"
                )
            return
        if source == "noeta":
            if detail.get("kind") == "approval":
                choice = ""
                if picked is not None:
                    choice = str((row["options"][picked] or {}).get("id") or "")
                if choice in ("allow", "always"):
                    await self.noeta_host.answer(
                        row["task_id"], row["request_id"], "allow", always=choice == "always"
                    )
                elif choice == "deny":
                    await self.noeta_host.answer(row["task_id"], row["request_id"], "deny")
                else:
                    await self.noeta_host.answer(
                        row["task_id"], row["request_id"], "deny", data={"message": text}
                    )
            else:
                questions: list[dict[str, Any]] = [
                    q for q in detail.get("questions") or [] if isinstance(q, dict)
                ] or [{"id": "0"}]
                answers: dict[str, dict[str, Any]] = {}
                draft = str(row.get("draft") or "").strip()
                for index, question in enumerate(questions):
                    qid = str(question.get("id", index))
                    labels = {
                        str(o.get("label"))
                        for o in question.get("options") or []
                        if isinstance(o, dict)
                    }
                    if index == 0 and picked is not None and text in labels:
                        answer: dict[str, Any] = {"selected": [text]}
                    else:
                        answer = {"other": text}
                    # The card's editable draft rides as the question's notes;
                    # the asks extension appends it to the result noeta renders.
                    if index == 0 and draft:
                        answer["notes"] = draft
                    answers[qid] = answer
                await self.noeta_host.answer(
                    row["task_id"], row["request_id"], data={"answers": answers}
                )
        elif source == "worker":
            engine_id = str(detail.get("ask_id") or row["request_id"].split(":", 1)[-1])
            reply = text
            if row["kind"] == "permission" and picked is not None:
                reply = "allow" if picked == 0 else "deny"
            await self.workers.answer(row["run_id"], engine_id, reply)

    async def _retry_model_failure(self, row: dict[str, Any], picked: int | None) -> None:
        """The first option is "fixed it, continue". A parented worker wakes
        its agent; a parentless CLI worker continues through Workers.send.
        The second option ("leave it") just closes the ask."""
        if picked != 0:
            return
        nudge = "模型的登录或额度问题已处理，请继续刚才中断的工作。"
        conversation = str(row.get("session_id") or "")
        if (row.get("session_kind") or "conversation") == "worker":
            worker_id = conversation or str(row.get("run_id") or "")
            try:
                worker_row = await self.workers.get_session(worker_id)
            except Exception as exc:
                raise ValueError(
                    f"could not load worker {worker_id} to continue it: {exc}"
                ) from exc
            parent = str(worker_row.get("conversation_id") or "")
            if not parent and worker_row.get("parent_kind") == "conversation":
                parent = str(worker_row.get("parent_id") or "")
            if parent:
                await self.routing.deliver_answer(parent, nudge, ask_id=row["id"])
                return
            run_id = str(worker_row.get("run_id") or row.get("run_id") or worker_id)
            try:
                await self.workers.send(run_id, nudge, speaker={"kind": "system"})
            except Exception as exc:
                raise ValueError(f"could not continue worker {worker_id}: {exc}") from exc
            return
        if conversation:
            await self.routing.deliver_answer(conversation, nudge, ask_id=row["id"])

    async def _apply_action(self, row: dict[str, Any], text: str, picked: int | None) -> None:
        detail = row["detail"] or {}
        action = str(detail.get("kind") or "")
        spec = detail.get("spec")
        if not isinstance(spec, dict):
            # 'agent_file' rows keep the spec beside the action.
            spec = {k: v for k, v in detail.items() if k != "kind"}
        if approves(text, picked):
            applier = self._appliers.get(action)
            if applier is None:
                raise LookupError(f"nothing applies {action!r} asks")
            message = await applier(dict(spec))
        else:
            message = str(detail.get("refusal") or "")
            if message and picked is None and text not in ACTION_OPTIONS:
                message += f"\n\n主人说：{text}"
        if not message:
            return
        try:
            await self.routing.deliver_answer(row["session_id"], message, ask_id=row["id"])
        except Exception:
            # The action already ran: reopening the ask would let a second
            # approval run it again.
            log.exception("asks: %s applied but its message was not delivered", row["id"])

    async def update_draft(self, ask_id: str, draft: str) -> dict[str, Any]:
        """Edit an open ask's inline draft; raises ``KeyError`` /
        ``ValueError`` (answered)."""
        row = await self.raw(ask_id)
        if row["status"] != "open":
            raise ValueError("the ask is answered")
        async with self.db.transaction() as conn:
            await store.update(conn, ask_id, draft=draft)
        view = await self.get(ask_id)
        await self._publish("upsert", view)
        return view

    async def expire(self, ask_id: str) -> None:
        """The request was withdrawn (cancelled, answered elsewhere)."""
        async with self.db.transaction() as conn:
            row = await store.expire(conn, ask_id)
        if row is None:
            return
        await self.things.close_ask(ask_id)
        await self._publish("remove", {"id": ask_id})

    # -- notification --------------------------------------------------------

    async def notify_target(self) -> dict[str, str]:
        """Where new asks are sent: ``{"channel", "chat_id"}`` (``web``:
        nowhere outside the shell)."""
        async with self.db.transaction() as conn:
            value = await store.get_setting(conn, store.NOTIFY_KEY)
        value = value if isinstance(value, dict) else {}
        return {
            "channel": str(value.get("channel") or WEB_CHANNEL),
            "chat_id": str(value.get("chat_id") or ""),
        }

    async def set_notify_target(self, channel: str, chat_id: str = "") -> None:
        """The owner's chosen channel (and their chat there) for new asks."""
        async with self.db.transaction() as conn:
            await store.set_setting(
                conn, store.NOTIFY_KEY, {"channel": channel, "chat_id": chat_id}
            )

    async def quiet_hours(self) -> dict[str, Any]:
        """``{"on", "from", "to"}``: when only urgent asks are sent out."""
        async with self.db.transaction() as conn:
            value = await store.get_setting(conn, store.QUIET_KEY)
        return {**QUIET_HOURS, **(value if isinstance(value, dict) else {})}

    async def set_quiet_hours(self, change: Mapping[str, Any]) -> None:
        """Merge ``change``; raises ``ValueError`` for a time that is none."""
        hours = {**await self.quiet_hours(), **change}
        for key in ("from", "to"):
            hours[key] = time.fromisoformat(str(hours[key])).strftime("%H:%M")
        async with self.db.transaction() as conn:
            await store.set_setting(
                conn,
                store.QUIET_KEY,
                {"on": bool(hours["on"]), "from": hours["from"], "to": hours["to"]},
            )
        await self.flush_notifications()

    async def _is_quiet(self) -> bool:
        hours = await self.quiet_hours()
        start, end = str(hours["from"]), str(hours["to"])
        if not hours["on"] or start == end:
            return False
        now = self.clock().strftime("%H:%M")
        return start <= now < end if start < end else now >= start or now < end

    async def _send_held(self) -> None:
        """Send what waited as soon as the quiet hours are over."""
        quiet = True  # they may have ended while the server was down
        while True:
            try:
                before, quiet = quiet, await self._is_quiet()
                if before and not quiet:
                    await self.flush_notifications()
            except Exception:
                log.exception("asks: sending what was held")
            await asyncio.sleep(QUIET_CHECK)

    async def mark_notified(self, ask_id: str, channel: str) -> bool:
        """Record a notification; True only for the first one."""
        async with self.db.transaction() as conn:
            return await store.mark_notified(conn, ask_id, channel)

    async def pending_notifications(self, channel: str) -> list[dict[str, Any]]:
        """Open asks not yet notified on ``channel``."""
        return [a for a in await self.list_open() if channel not in a["notified_channels"]]

    async def flush_notifications(self) -> int:
        """Retry notifications that could not be sent earlier (e.g. the owner's
        DM chat id was not known yet). Safe to call repeatedly."""
        target = await self.notify_target()
        if target["channel"] == WEB_CHANNEL:
            return 0
        pending = await self.pending_notifications(target["channel"])
        for view in pending:
            await self._notify(view)
        return len(pending)

    async def _notify(self, view: dict[str, Any]) -> None:
        target = await self.notify_target()
        channel, chat_id = target["channel"], target["chat_id"]
        if channel == WEB_CHANNEL or (not view["urgent"] and await self._is_quiet()):
            return
        # Saved before the owner wrote to the bot there: their DM is known only now.
        chat_id = chat_id or await self.routing.owner_dm_chat(channel) or ""
        if not chat_id:
            return
        if not await self.mark_notified(view["id"], channel):
            return
        lines = [f"待确认：{view['title'] or view['question']}", view["question"]]
        lines += [f"{n}. {o['label']}" for n, o in enumerate(view["options"], 1)]
        lines.append(
            "请在 Prakta 中打开这一项并填写。"
            if view["fields"]
            else f"回复本通知并输入序号；多个事项时可发送“{view['id']} <序号>”。"
        )
        # Inline buttons for channels that render them (Telegram). The numbered
        # text stays as the fallback for every channel and for typing a reply.
        buttons: tuple[tuple[tuple[str, str], ...], ...] = tuple(
            ((str(o.get("label") or n + 1), f"ask:{view['id']}:{n}"),)
            for n, o in enumerate(view["options"])
        )
        try:
            topic_id = await self._notification_topic(view, channel, chat_id)
            message_id = await self.routing.send(
                OutboundMessage(
                    channel=channel,
                    chat_id=chat_id,
                    text="\n".join(lines),
                    buttons=buttons,
                    topic_id=topic_id or None,
                )
            )
            known_kind = await self.routing.chat_kind(channel, chat_id)
            owner_dm = await self.routing.is_owner_dm_chat(channel, chat_id)
            chat_kind = "group" if known_kind == "group" else "owner_dm" if owner_dm else known_kind
            async with self.db.transaction() as conn:
                await store.save_notification(
                    conn,
                    view["id"],
                    channel,
                    chat_id=chat_id,
                    message_id=message_id,
                    topic_id=topic_id,
                    chat_kind=chat_kind,
                )
        except Exception:
            log.exception("asks: notifying %s on %s failed", view["id"], channel)
            async with self.db.transaction() as conn:
                await store.unmark_notified(conn, view["id"], channel)

    async def _notification_topic(self, view: dict[str, Any], channel: str, chat_id: str) -> str:
        """The source conversation's topic for this chat, when it has one.

        Worker asks name their worker session as ``session_id``; follow it to
        the conversation that started the worker. An unrelated conversation
        must not lend its topic to a notification.
        """
        pending = [str(view.get("session_id") or "")]
        pending.extend(str(value) for value in view.get("also_shown_in") or ())
        seen: set[str] = set()
        while pending:
            session_id = pending.pop(0)
            if not session_id or session_id in seen:
                continue
            seen.add(session_id)
            topic = await self.routing.notification_topic(session_id, channel, chat_id)
            if topic is not None:
                return topic
            try:
                session = await self.workers.get_session(session_id)
            except KeyError:
                continue
            parent = str(session.get("conversation_id") or "")
            if parent:
                pending.append(parent)
        return ""

    async def _publish(self, op: str, data: dict[str, Any]) -> None:
        if self.live is None:
            return
        try:
            await self.live.publish_now("asks", op, data)
        except Exception:
            log.exception("asks: publishing %s failed", op)


def _view(row: dict[str, Any], notified: list[str]) -> dict[str, Any]:
    answered = row["status"] == "answered"
    answer = None
    if answered and row["answer"]:
        picked = row["picked_index"]
        answer = {
            "kind": "option" if picked is not None else "text",
            "option_index": picked,
            "text": row["answer"],
            "at": _iso(row["answered_at"]),
            "by": row["answered_by"] or {"kind": "owner", "id": "owner", "name": "你"},
        }
    quote = _decode_quote(row["quote"])
    return {
        "id": row["id"],
        "source": SOURCE_VIEW.get(row["source"], "system"),
        "session_id": row["session_id"],
        "also_shown_in": list(row["also_shown_in"] or []),
        "thing_id": row["thing_id"] or None,
        "title": row["title"],
        "question": row["question"],
        "urgent": bool(row["urgent"]),
        "facts": list(row["facts"] or []),
        "options": [
            {"label": str(o.get("label")), "description": o.get("description") or None}
            for o in row["options"] or []
        ],
        "allow_text": row["free_text_allowed"],
        "draft": row["draft"] or None,
        "quote": quote,
        "fields": row["fields"],
        "extra_actions": list(row["extra_actions"] or []),
        "state": "open" if row["status"] == "open" else "answered",
        "answer": answer,
        "answered_at": _iso(row["answered_at"]),
        "created_at": _iso(row["created_at"]),
        "notified_channels": notified,
    }
