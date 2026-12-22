"""Terminals for the shell: the live socket's ``terminal:<id>`` topics.

Each id names one PTY on a machine's daemon, opened where the composition
root's resolver says when the first viewer attaches. Frames follow
``LiveTerminalOpen`` / ``LiveTerminalOutput`` / ``LiveTerminalExit`` in
``schemas/api.yaml``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .handle import Terminal

if TYPE_CHECKING:
    from .facade import Machines

log = logging.getLogger(__name__)

Send = Callable[[dict[str, Any]], Awaitable[None]]
#: ``code`` of the exit frame when no shell ran (``reason`` says why).
NOT_OPENED = -1


@dataclass(frozen=True, slots=True)
class TerminalPlace:
    """Where a terminal id's PTY opens: a machine, a directory on it and
    variables laid over the daemon's environment."""

    machine_id: str
    cwd: str
    env: Mapping[str, str] = field(default_factory=dict)


Resolve = Callable[[str], Awaitable[TerminalPlace]]


@dataclass(slots=True)
class _Open:
    terminal: Terminal
    cols: int
    rows: int
    viewers: int = 0
    reaper: asyncio.Task[None] | None = None


class TerminalRelay:
    """Serves ``terminal:<id>`` for the live socket (``prakta.live.TerminalHandler``).

    * One PTY per id. Every viewer (another browser tab, a reconnected
      socket) gets the daemon's kept scrollback, then live output.
    * A PTY nobody watches for ``idle_seconds`` is closed, so switching
      sessions in the shell keeps the shell but leaving it does not leak.
    * When the shell exits every viewer gets ``exit``; the next attach opens
      a new one. A place that cannot be resolved or opened answers ``exit``
      with ``code`` :data:`NOT_OPENED` and a ``reason``.
    """

    def __init__(
        self,
        machines: Machines,
        resolve: Resolve,
        *,
        idle_seconds: float = 1800.0,
        cols: int = 120,
        rows: int = 30,
    ) -> None:
        self._machines = machines
        self._resolve = resolve
        self.idle_seconds = idle_seconds
        self._size = (cols, rows)
        self._open: dict[str, _Open] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def is_open(self, terminal_id: str) -> bool:
        return terminal_id in self._open

    async def attach(self, terminal_id: str, send: Send) -> Callable[[], Awaitable[None]]:
        topic = f"terminal:{terminal_id}"
        async with self._lock(terminal_id):
            entry = self._open.get(terminal_id)
            if entry is None:
                try:
                    entry = await self._start(terminal_id)
                except Exception as exc:  # noqa: BLE001 -- every failure is told to the viewer
                    log.info("terminal %s did not open: %s", terminal_id, exc)
                    await send(
                        {"op": "exit", "topic": topic, "code": NOT_OPENED, "reason": _reason(exc)}
                    )
                    return _nothing
            entry.viewers += 1
            if entry.reaper is not None:
                entry.reaper.cancel()
                entry.reaper = None
            await send({"op": "open", "topic": topic, "cols": entry.cols, "rows": entry.rows})
        relay = asyncio.create_task(self._relay(terminal_id, entry, send))

        async def detach() -> None:
            relay.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await relay
            await self._leave(terminal_id, entry)

        return detach

    async def input(self, terminal_id: str, data: str) -> None:
        entry = self._open.get(terminal_id)
        if entry is not None:
            await entry.terminal.write(data)

    async def resize(self, terminal_id: str, cols: int, rows: int) -> None:
        entry = self._open.get(terminal_id)
        if entry is not None:
            entry.cols, entry.rows = cols, rows
            await entry.terminal.resize(cols, rows)

    async def close_all(self) -> None:
        """Close every PTY (server shutdown): nothing would know them after a restart."""
        for terminal_id in list(self._open):
            await self._close(terminal_id)

    # ------------------------------------------------------------ internals

    def _lock(self, terminal_id: str) -> asyncio.Lock:
        return self._locks.setdefault(terminal_id, asyncio.Lock())

    async def _start(self, terminal_id: str) -> _Open:
        place = await self._resolve(terminal_id)
        cols, rows = self._size
        terminal = await self._machines.open_terminal(
            place.machine_id, place.cwd, cols=cols, rows=rows, env=dict(place.env)
        )
        entry = _Open(terminal, cols, rows)
        self._open[terminal_id] = entry
        return entry

    async def _relay(self, terminal_id: str, entry: _Open, send: Send) -> None:
        topic = f"terminal:{terminal_id}"
        reason = ""
        try:
            async for chunk in entry.terminal.output():
                await send({"op": "output", "topic": topic, "data": chunk})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- the machine went away for good
            reason = _reason(exc)
        if self._open.get(terminal_id) is entry:
            del self._open[terminal_id]
        code = entry.terminal.exit_code
        frame: dict[str, Any] = {
            "op": "exit",
            "topic": topic,
            "code": NOT_OPENED if code is None else code,
        }
        if reason:
            frame["reason"] = reason
        await send(frame)

    async def _leave(self, terminal_id: str, entry: _Open) -> None:
        async with self._lock(terminal_id):
            entry.viewers -= 1
            if entry.viewers > 0 or self._open.get(terminal_id) is not entry:
                return
            entry.reaper = asyncio.create_task(self._reap(terminal_id, entry))

    async def _reap(self, terminal_id: str, entry: _Open) -> None:
        await asyncio.sleep(self.idle_seconds)
        async with self._lock(terminal_id):
            if entry.viewers == 0 and self._open.get(terminal_id) is entry:
                entry.reaper = None
                await self._close(terminal_id)

    async def _close(self, terminal_id: str) -> None:
        entry = self._open.pop(terminal_id, None)
        if entry is None:
            return
        if entry.reaper is not None and entry.reaper is not asyncio.current_task():
            entry.reaper.cancel()
        with contextlib.suppress(Exception):
            await entry.terminal.close()


async def _nothing() -> None:
    return None


def _reason(exc: BaseException) -> str:
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc) or type(exc).__name__
