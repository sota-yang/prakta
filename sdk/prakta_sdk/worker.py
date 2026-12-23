"""Worker plugin contract (Decisions 16-21).

A worker is an engine adapter (Claude Code, Codex, noeta, ...). Plugins
subclass :class:`Worker` and register it under the ``prakta.workers`` entry
point group. The server discovers workers, calls :meth:`check` to learn
install/login state, :meth:`found` for owner-terminal sessions, and
:meth:`start`/:meth:`attach` to run one :class:`Run`.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .context import PluginContext
from .events import WorkerEvent
from .machine import Machine

#: Every reasoning effort a model may name, weakest first.
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max", "ultra")
#: The quick picks a worker may mark a model for (:attr:`ModelInfo.tier`).
TIERS = ("fast", "balanced", "deep")


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """One model a worker can run."""

    id: str
    name: str = ""
    #: The :data:`EFFORTS` it supports; empty when it takes none.
    effort: tuple[str, ...] = ()
    default: bool = False
    provider: str = ""
    description: str = ""
    #: What the engine uses when no effort is picked; "" when unknown.
    default_effort: str = ""
    #: The quick pick this model serves, one of :data:`TIERS`, or "".
    tier: str = ""


@dataclass(frozen=True, slots=True)
class CheckResult:
    """The state of the engine on a machine."""

    installed: bool
    version: str = ""
    logged_in: bool = False
    detail: str = ""
    models: tuple[ModelInfo, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TerminalSession:
    """An owner session discovered in the engine's own session store
    (Decision 20): a Claude Code process the owner opened in a terminal.

    Such a session is read-only from Prakta while the terminal process is
    alive; it may be attached for inspection via :meth:`Worker.attach`.
    """

    run_id: str
    machine_id: str
    cwd: str
    started_at: str = ""
    model: str = ""
    status: str = ""
    name: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StartOptions:
    """Options for :meth:`Worker.start`. ``resume`` is an engine run id."""

    model: str = ""
    effort: str = ""
    read_only: bool = False
    resume: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    config_dir: str = ""


@dataclass(frozen=True, slots=True)
class RunEvent:
    """One event of a run and where it came from.

    ``index`` is 1-based within this :class:`Run` object; ``process_id`` and
    ``line`` name the machine output line that produced it, so a consumer
    that persisted them can :meth:`Worker.attach` after a restart and resume
    right after that line. ``line_seq`` is the event's ordinal among the
    events one source line produced; together with ``process_id``/``line`` it
    identifies an event across an overlapping replay.
    """

    index: int
    event: WorkerEvent
    process_id: str = ""
    line: int = 0
    line_seq: int = 0


class Run(ABC):
    """One worker session.

    Events are the six unified types from :mod:`prakta_sdk.events` in order.
    Each time the engine goes idle (its work for the input so far is done)
    it emits :class:`Ended` and :meth:`stream` ends; :meth:`say` afterwards
    continues the same engine session (relaunching the engine if needed)
    and a new :meth:`stream` call picks up the new events.
    """

    #: Server-assigned run id (stable across reconnects).
    id: str = ""
    #: The engine's own session/thread id once known (what resume uses).
    session_id: str = ""

    @abstractmethod
    def events(self) -> AsyncIterator[WorkerEvent]:
        """Yield unified events from the beginning of this run, including
        replay of events buffered before a subscriber attached."""

    async def stream(self, after: int = 0) -> AsyncIterator[RunEvent]:
        """Events with their positions, after index ``after``.

        The default numbers :meth:`events` without machine positions;
        engines that read machine output override it.
        """
        index = 0
        async for event in self.events():
            index += 1
            if index > after:
                yield RunEvent(index, event)

    def state(self) -> dict[str, Any]:
        """JSON-serialisable state :meth:`Worker.attach` needs to resume this
        run after a server restart (process id, engine session, open asks)."""
        return {"session_id": self.session_id}

    @abstractmethod
    async def say(self, text: str) -> None:
        """Send text as a mid-turn or next-turn user message.

        Implementations map this to the engine's steer/input channel; the
        protocol differences (absorbed vs queued) are the worker's concern.
        """

    async def configure(self, *, model: str, effort: str) -> None:
        """Use ``model`` and ``effort`` from the next turn on; an empty model
        keeps the one it has, an empty effort leaves the choice to the engine.

        A turn already running keeps what it started with. The new pair must
        survive :meth:`state` / :meth:`Worker.attach`. Engines that cannot
        change a session's model leave this unimplemented.
        """
        raise NotImplementedError(f"{type(self).__name__} cannot change its model")

    @abstractmethod
    async def answer(self, ask_id: str, answer: str) -> None:
        """Answer an :class:`Asked` event's question/permission.

        For choice questions ``answer`` is the chosen option label (a JSON
        object maps several questions by text or id); free text is the
        literal answer. Permission asks accept ``"allow"`` or ``"deny"``
        (case-insensitive) or a label.
        """

    @abstractmethod
    async def stop(self) -> None:
        """Interrupt the run and terminate the engine process group."""


class Worker(ABC):
    """Base class for worker engine plugins.

    The server constructs a worker with its :class:`PluginContext` (settings
    and secrets from the plugin's manifest); ``context`` may be omitted in
    tests.
    """

    #: Stable worker id, also the entry point name (e.g. ``claude_code``).
    name: str = ""

    def __init__(self, context: PluginContext | None = None) -> None:
        self.context = context or PluginContext(name=self.name)

    @abstractmethod
    def models(self) -> Sequence[ModelInfo]:
        """The models known without asking the engine: a built-in catalog and
        any local configuration. Used until :meth:`check` reported some."""

    @abstractmethod
    async def check(self, machine: Machine) -> CheckResult:
        """Inspect the engine on ``machine``: install, version, login and
        available models (what the engine itself lists, where it can). Must
        be safe to call repeatedly and must not start a run."""

    def install_argv(self, machine: Machine, *, upgrade: bool = False) -> Sequence[str] | None:
        """The official install/upgrade command the machine daemon should run.

        Return ``None`` when this worker declares no managed install (the UI
        then keeps the manual-install hint). The command runs with the daemon's
        environment; it must be non-interactive.
        """
        return None

    @abstractmethod
    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        """Discover the owner's live terminal sessions for this engine on
        ``machine`` (Decision 20), by reading its session directory.
        Returns [] when none exist.

        The configured session/config dir comes from the machine record
        (``MachineInfo.claude_config_dir``); implementations must not assume
        the shell's ``CLAUDE_CONFIG_DIR``.
        """

    @abstractmethod
    async def start(
        self,
        machine: Machine,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None = None,
    ) -> Run:
        """Start a run in ``where`` (an absolute worktree/project path).

        ``prompt`` is the first user message. ``read_only`` enforces review
        mode (Claude Code ``plan``, Codex ``read-only``); noeta workers must
        always receive an explicit permission mode (Decision 18).
        ``resume`` continues an engine session id when given.
        """

    @abstractmethod
    async def attach(
        self,
        machine: Machine,
        run_id: str,
        after_line: int = 0,
        *,
        state: Mapping[str, Any] | None = None,
    ) -> Run:
        """Attach to an existing run.

        With ``state`` (a :meth:`Run.state` persisted by the server) this
        resumes a Prakta-managed run: events continue right after machine
        output line ``after_line``. Without it, ``run_id`` is an engine
        session id of an owner terminal session, attached view-only.
        """


class BufferedRun(Run):
    """A :class:`Run` that keeps its events in memory.

    Engine adapters call :meth:`emit` as they translate output, :meth:`finish`
    once the engine went idle and :meth:`reopen` when new input restarts
    work. Every subscriber sees the whole buffer.
    """

    def __init__(self) -> None:
        self._buffer: list[RunEvent] = []
        self._finished = False
        self._changed = asyncio.Event()

    @property
    def finished(self) -> bool:
        """True while the engine is idle after its last :class:`Ended`."""
        return self._finished

    @property
    def last_index(self) -> int:
        return len(self._buffer)

    def emit(
        self,
        event: WorkerEvent,
        *,
        process_id: str = "",
        line: int = 0,
        line_seq: int = 0,
    ) -> RunEvent:
        item = RunEvent(len(self._buffer) + 1, event, process_id, line, line_seq)
        self._buffer.append(item)
        self._wake()
        return item

    def finish(self) -> None:
        self._finished = True
        self._wake()

    def reopen(self) -> None:
        self._finished = False
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def stream(self, after: int = 0) -> AsyncIterator[RunEvent]:
        position = after
        while True:
            while position < len(self._buffer):
                position += 1
                yield self._buffer[position - 1]
            if self._finished:
                return
            await self._changed.wait()

    async def events(self) -> AsyncIterator[WorkerEvent]:
        async for item in self.stream():
            yield item.event
