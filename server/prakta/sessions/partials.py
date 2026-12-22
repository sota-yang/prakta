"""Streamed model output of agent conversations as ``LivePartial`` upserts."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from prakta.live import Live
from prakta.noeta_host import ModelDelta

log = logging.getLogger("prakta.sessions")

#: Fragments are coalesced for this long, so a reply streams in a few frames
#: a second rather than one per token.
FLUSH_SECONDS = 0.1
#: Resolved task ids kept before the cache starts over.
RESOLVED_KEEP = 1024
_TYPES = {"text": "said", "thinking": "thought"}

Resolve = Callable[[str], Awaitable[str | None]]


class PartialRelay:
    """Relays noeta's streamed fragments to ``session:<id>``.

    Each frame is an ``upsert`` of ``{"session_id", "partial", "reset"?}``,
    ``partial`` a ``said``/``thought`` event with ``partial: true`` carrying
    the text since the frame before (the shape worker sessions stream).
    ``reset: true`` marks the first fragment of a new model call or of a
    retry: the client drops the partial text it shows.

    ``resolve(task_id)`` names the conversation a task is the live segment
    of, or ``None`` (a sub-agent's task): its fragments are dropped.
    """

    def __init__(self, live: Live, resolve: Resolve, *, interval: float = FLUSH_SECONDS) -> None:
        self.live = live
        self.resolve = resolve
        self.interval = interval
        self._sessions: dict[str, str | None] = {}
        self._resolving: dict[str, list[ModelDelta]] = {}
        self._calls: dict[str, tuple[str, int, int]] = {}
        self._pending: dict[str, list[list[Any]]] = {}
        self._timer: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def add(self, task_id: str, delta: ModelDelta) -> None:
        if delta.kind not in _TYPES or not delta.text:
            return
        if task_id in self._sessions:
            session_id = self._sessions[task_id]
            if session_id is not None:
                self._queue(session_id, task_id, delta)
            return
        waiting = self._resolving.get(task_id)
        if waiting is not None:
            waiting.append(delta)
            return
        self._resolving[task_id] = [delta]
        task = asyncio.get_running_loop().create_task(self._resolve(task_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for task in list(self._tasks):
            task.cancel()
        self._pending.clear()
        self._resolving.clear()

    async def _resolve(self, task_id: str) -> None:
        try:
            session_id = await self.resolve(task_id)
        except LookupError:
            session_id = None
        except Exception:
            log.exception("sessions: resolving the conversation of %s failed", task_id)
            session_id = None
        if len(self._sessions) >= RESOLVED_KEEP:
            self._sessions.clear()
        self._sessions[task_id] = session_id
        for delta in self._resolving.pop(task_id, []):
            if session_id is not None:
                self._queue(session_id, task_id, delta)

    def flush(self, session_id: str) -> None:
        """Send what is pending for ``session_id`` now: called before the
        session's new entries are published, so no fragment of a reply
        reaches a client after the reply itself."""
        runs = self._pending.pop(session_id, None)
        if runs:
            self._send(session_id, runs)

    def _queue(self, session_id: str, task_id: str, delta: ModelDelta) -> None:
        call = (task_id, delta.call_seq, delta.attempt)
        reset = self._calls.get(session_id) != call
        self._calls[session_id] = call
        kind = _TYPES[delta.kind]
        runs = self._pending.setdefault(session_id, [])
        if runs and runs[-1][0] == kind and not reset:
            runs[-1][1] += delta.text
        else:
            runs.append([kind, delta.text, reset])
        if self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self.interval, self._flush)

    def _flush(self) -> None:
        self._timer = None
        pending, self._pending = self._pending, {}
        for session_id, runs in pending.items():
            self._send(session_id, runs)

    def _send(self, session_id: str, runs: list[list[Any]]) -> None:
        for kind, text, reset in runs:
            data: dict[str, Any] = {
                "session_id": session_id,
                "partial": {"type": kind, "text": text, "partial": True},
            }
            if reset:
                data["reset"] = True
            self.live.fan_out(f"session:{session_id}", "upsert", data)
