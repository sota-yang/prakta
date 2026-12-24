"""The per-plugin context handed to everything a plugin runs."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from .contributions import ConnectedModel
from .machine import Machine


@runtime_checkable
class SecretAccessor(Protocol):
    """Read-only access to the owner's secrets file (Decision 12).

    Agent tool code is denied the secrets path; plugin code reaches secrets
    only through this accessor.
    """

    async def get(self, key: str) -> str:
        """Return the secret ``key`` or ``""`` when unset."""
        ...

    async def require(self, key: str) -> str:
        """Return the secret or raise :class:`KeyError` when unset."""
        ...


@dataclass(frozen=True, slots=True)
class BotInfo:
    """A Bot as a scheduled job sees it. ``main`` marks the owner's main Bot;
    ``memories_changed_at`` is in epoch seconds, 0 when it has none."""

    id: str
    name: str
    main: bool = False
    memories: int = 0
    memories_changed_at: float = 0.0


@dataclass(frozen=True, slots=True)
class PluginContext:
    """Everything a plugin's code may use.

    ``settings`` is the plugin's resolved mapping (manifest defaults over
    stored values); ``data_dir`` is this plugin's private directory under
    ``plugin-data/<name>`` (created on demand); ``log`` is a logger named
    for the plugin. ``machine`` is the main machine when the caller has one
    connected. ``messenger`` is set only for a scheduled job's run: see
    :meth:`message_agent`.
    ``skills`` returns the skills directories Prakta's agents read (see
    :meth:`skill_dirs`).

    When the plugin acts for one Bot, ``bot_id`` names it and ``settings``
    carry that Bot's values of the ``scope: bot`` fields. ``task_id`` is the
    conversation an action was started from, ``caller`` who started it.
    """

    name: str
    settings: dict[str, Any] = field(default_factory=dict)
    secrets: SecretAccessor | None = None
    data_dir: str = ""
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("prakta.plugin"))
    machine: Machine | None = None
    messenger: Callable[[str, str], Awaitable[None]] | None = None
    skills: Callable[[], Sequence[str]] | None = None
    bot_id: str = ""
    task_id: str = ""
    caller: Literal["", "owner", "bot"] = ""
    reporter: Callable[[str, str, str, Mapping[str, Any]], Awaitable[None]] | None = None
    bot_list: Callable[[], Awaitable[Sequence[BotInfo]]] | None = None
    model_list: Callable[[], Awaitable[Sequence[ConnectedModel]]] | None = None

    async def models(self) -> Sequence[ConnectedModel]:
        """The models connected to Prakta, the default one first, each with
        where it is reached."""
        return await self.model_list() if self.model_list is not None else ()

    async def secret(self, key: str) -> str:
        """Convenience wrapper around :attr:`secrets`."""
        if self.secrets is None:
            raise RuntimeError("this plugin has no secret accessor")
        return await self.secrets.get(key)

    def skill_dirs(self) -> tuple[str, ...]:
        """The skills directories (on the server's filesystem) agents read
        right now: every enabled plugin's and the data dir's. A worker copies
        them onto its machine with :func:`prakta_sdk.install_skills`."""
        return tuple(self.skills()) if self.skills is not None else ()

    async def message_agent(self, text: str, agent_id: str = "") -> None:
        """Send ``text`` to an agent as the running schedule's message.

        ``agent_id`` empty means the agent the schedule targets. The agent
        does the work in its own conversation; a job never writes agent
        files itself.
        """
        if self.messenger is None:
            raise RuntimeError("only a scheduled job's context can message an agent")
        await self.messenger(text, agent_id)

    async def bots(self) -> Sequence[BotInfo]:
        """The owner's Bots a job may message, the main one first."""
        if self.bot_list is None:
            raise RuntimeError("this plugin context cannot list Bots")
        return await self.bot_list()

    async def emit(
        self, event: str, *, key: str, text: str = "", data: Mapping[str, Any] | None = None
    ) -> None:
        """Report one of the events the manifest declares.

        Bots with a rule on it start a task. ``key`` identifies the
        occurrence: reporting the same one again does nothing, so a poll may
        repeat what it sees. ``text`` says what happened in one sentence and
        ``data`` carries the declared details; both are handed to the Bot.
        """
        if self.reporter is None:
            raise RuntimeError("this plugin context cannot report events")
        await self.reporter(event, key, text, data or {})
