"""Channel plugin contract (Decision 28).

A channel plugin receives outside messages as :class:`InboundMessage` and
sends :class:`OutboundMessage`. The server installs a :class:`ChannelHost`
through :func:`set_host` at startup, so the SDK never imports the server.

Outbound delivery is built on a noeta ``Extension`` subclass provided here
(:class:`OutboundExtension`): it watches the task event log and tracks a
delivered-through cursor in its own recorded state, matching noeta's
``delivered_through`` redelivery contract.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from noeta.core.events import Recorded
    from noeta.core.extension import TaskView

    from .context import PluginContext

log = logging.getLogger("prakta_sdk.channels")


@dataclass(frozen=True, slots=True)
class InboundFile:
    """A picture or a file that came with a message."""

    #: What :meth:`Channel.fetch` needs to get it.
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """One incoming platform message, normalized by the channel plugin."""

    channel: str
    chat_id: str
    chat_title: str = ""
    chat_kind: str = "dm"  # "dm" | "group"
    sender_id: str = ""
    sender_name: str = ""
    is_owner: bool = False
    text: str = ""
    message_id: str = ""
    reply_to_id: str = ""
    quoted_text: str = ""
    mentions_bot: bool = False
    topic_id: str = ""
    at: str = ""
    #: Fetched by the host when a Bot answers in this chat.
    files: tuple[InboundFile, ...] = ()
    #: Platform-specific raw payload for the plugin's own use.
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OutboundMessage:
    """A message to post to a platform chat.

    ``buttons`` is optional inline keyboard rows; each button is
    ``(label, callback_data)``. ``callback_data`` is opaque to the channel
    and bounded by the platform (Telegram: 64 bytes).
    """

    channel: str
    chat_id: str
    text: str
    reply_to_id: str | None = None
    mention_ids: tuple[str, ...] = ()
    topic_id: str | None = None
    buttons: tuple[tuple[tuple[str, str], ...], ...] = ()


@dataclass(frozen=True, slots=True)
class CallbackEvent:
    """A button press on an inline keyboard (channel -> host).

    ``is_owner`` is the channel's normalized owner decision, made from the
    platform sender id and the same settings as inbound messages. Group
    callbacks must not be trusted without it. ``topic_id`` is the forum/thread
    id when the provider exposes it on the callback.
    """

    data: str
    channel: str
    chat_id: str
    user_id: str
    message_id: str = ""
    is_owner: bool = False
    chat_kind: str = ""  # "dm" | "group" | "" (unknown; the host verifies)
    topic_id: str = ""


@dataclass(frozen=True, slots=True)
class CallbackResult:
    """What the host did with a callback.

    ``handled`` stops dispatch to other handlers. ``ok`` controls error
    feedback; ``clear`` asks the channel to remove/disable the keyboard only
    after the answer reached its destination (or was already settled).
    """

    handled: bool = False
    ok: bool = False
    toast: str = ""
    clear: bool = False


class ChannelHost(Protocol):
    """What the server offers channel plugins. Installed via :func:`set_host`."""

    async def inbound(self, msg: InboundMessage) -> bool:
        """Resolve the binding for ``msg`` and deliver it to the agent. True
        when a Bot is going to answer it.

        Implementations apply Decisions 14 (unbound chats), 22 (turn cause),
        23 (dedupe) and the sandbox policy (Decision 13).
        """
        ...

    async def callback(self, event: CallbackEvent) -> CallbackResult:
        """Handle an inline-button press (e.g. answering an ask)."""
        ...

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg`` through the channel that owns ``channel`` and return
        the platform message id."""
        ...

    async def settings(self, channel: str) -> dict[str, Any]:
        """The channel plugin's resolved settings (secrets excluded)."""
        ...

    async def secret(self, key: str) -> str:
        """A secret value for the active plugin, from the secrets file."""
        ...


_host: ChannelHost | None = None


def set_host(host: ChannelHost | None) -> None:
    """Install or clear the process-wide :class:`ChannelHost`.

    The server composition root calls this once at startup; tests and
    standalone channel drivers may install a fake.
    """
    global _host
    _host = host


def get_host() -> ChannelHost:
    """Return the installed host. Raises if the server has not installed one."""
    if _host is None:
        raise RuntimeError(
            "prakta_sdk.channels: no ChannelHost installed; "
            "the server must call set_host() at startup"
        )
    return _host


async def inbound(msg: InboundMessage) -> bool:
    """Convenience entry point: deliver ``msg`` through the installed host."""
    return await get_host().inbound(msg)


async def callback(event: CallbackEvent) -> CallbackResult:
    """Convenience entry point: route an inline-button press to the host."""
    return await get_host().callback(event)


async def outbound(msg: OutboundMessage) -> str:
    """Convenience entry point: send ``msg`` through the installed host."""
    return await get_host().send(msg)


class Channel(ABC):
    """Base class for channel plugins.

    ``name`` is the channel id (e.g. ``telegram``). :meth:`run` is invoked
    by the server with a stop event and must push messages via
    :func:`inbound` (or the host directly).
    """

    name: str = ""
    #: What the owner reads; empty is the plugin's title. A plugin with several
    #: channels gives each its own.
    title: str = ""
    #: Send features. The host clears ``reply_to_id`` / ``mention_ids`` for a
    #: channel without them, so it only ever gets plain messages.
    supports_reply_to: bool = False
    supports_mentions: bool = False
    #: The channel posts from the owner's own account; the host appends the
    #: signature line to every message it sends through it.
    owner_account: bool = False

    async def wanted(self, ctx: PluginContext) -> bool:
        """Whether there is something to listen to as the plugin is set up now.
        One that is not wanted does not run and is no place to write to; it is
        asked again when the settings change."""
        return True

    async def fetch(self, msg: InboundMessage, file: InboundFile) -> bytes:
        """The content of one of ``msg.files``."""
        raise NotImplementedError

    @abstractmethod
    async def run(self, stop: Any) -> None:
        """Listen until ``stop`` is set (an :class:`asyncio.Event`)."""

    @abstractmethod
    async def send(self, msg: OutboundMessage) -> str:
        """Post one message and return its platform id."""


# A sender maps an agent-produced text to an OutboundMessage for the channel.
SendFn = Callable[[OutboundMessage], Awaitable[str]]


class OutboundExtension:
    """Helper base for the outbound noeta Extension a channel installs.

    Subclasses set ``name`` and override :meth:`messages_for`; this base
    keeps the delivered-through cursor: after an event whose messages were
    all sent, the event's seq is recorded under the extension's own name,
    :meth:`reduce` folds it into ``{"through": <seq>}`` and
    :meth:`delivered_through_cursor` reports it, so noeta redelivers the
    events after it when the task is claimed again (at least once).

    An event that produces no message records nothing (the log does not
    grow per event), and the extension's own records are skipped: noeta
    passes them to ``on_event`` too, so recording on them would recurse.

    This is intentionally *not* a :class:`noeta.Extension` subclass at class
    definition time: plugins may import public noeta and subclass
    ``noeta.Extension`` themselves, composing this helper. To use it, mix it
    into an ``Extension`` subclass ahead of ``Extension`` (so these state
    methods win) and call :meth:`handle_event` from ``on_event`` and
    :meth:`delivered_through_cursor` from ``delivered_through``.
    """

    name: str = "prakta_outbound"

    def initial_state(self) -> Any:
        return None

    def reduce(self, state: Any, kind: str, data: Any) -> Any:
        """Fold a ``delivered`` record into ``{"through": <seq>}``."""
        if kind == "delivered" and isinstance(data, dict) and isinstance(data.get("through"), int):
            return {**(state if isinstance(state, dict) else {}), "through": data["through"]}
        return state

    def continue_state(self, state: Any) -> Any:
        """A continuation starts without a cursor: the seq belongs to the
        source task's log."""
        return None

    def delivered_through_cursor(self, view: TaskView) -> int | None:
        """Read the cursor from the extension's folded state.

        The state is ``{"through": <seq>}`` once the extension records a
        cursor; ``None`` before the first send (no redelivery).
        """
        state = view.state.ext.get(self.name)
        if isinstance(state, dict) and isinstance(state.get("through"), int):
            return state["through"]
        return None

    def is_own_record(self, recorded: Recorded) -> bool:
        """Whether ``recorded`` is one of this extension's own records."""
        return getattr(getattr(recorded, "event", None), "extension", None) == self.name

    async def handle_event(
        self,
        view: TaskView,
        recorded: Recorded,
        *,
        send: SendFn,
    ) -> None:
        """Handle one recorded event, sending any outbound message.

        After the sends the cursor is recorded via ``view.record`` so the ack
        is atomic with the task log append; a failed send records nothing,
        so the event is retried on the next claim. Subclasses normally
        override :meth:`messages_for` instead of this method.
        """
        if self.is_own_record(recorded):
            return
        try:
            messages = await self.messages_for(view, recorded)
            for message in messages:
                await send(message)
        except Exception:
            log.exception("outbound extension %s failed at seq %s", self.name, recorded.seq)
            return
        if messages:
            view.record(self.name, "delivered", {"through": recorded.seq})

    async def messages_for(self, view: TaskView, recorded: Recorded) -> list[OutboundMessage]:
        """Map one event to zero or more outbound messages. Override."""
        return []
