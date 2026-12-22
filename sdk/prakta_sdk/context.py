"""The per-plugin context handed to cards, panels and jobs."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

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
class PluginContext:
    """Everything a plugin's card/panel/job may use.

    ``settings`` is the plugin's resolved mapping (manifest defaults over
    stored values); ``data_dir`` is this plugin's private directory under
    ``plugin-data/<name>`` (created on demand); ``log`` is a logger named
    for the plugin. ``machine`` is the main machine when the caller has one
    connected (cards and jobs run their commands there). ``messenger`` is
    set only for a scheduled job's run: see :meth:`message_agent`.
    ``skills`` returns the skills directories Prakta's agents read (see
    :meth:`skill_dirs`).
    """

    name: str
    settings: dict[str, Any] = field(default_factory=dict)
    secrets: SecretAccessor | None = None
    data_dir: str = ""
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("prakta.plugin"))
    machine: Machine | None = None
    messenger: Callable[[str, str], Awaitable[None]] | None = None
    skills: Callable[[], Sequence[str]] | None = None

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
