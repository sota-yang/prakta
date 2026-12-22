"""The demo worker: replays a recorded demo-world worker session in-process.

The world file records each session's visible events (says, tool steps, the
final report). This worker maps them onto the SDK's unified events with a
small delay so the server's pump observes them in order, without any engine
process. The prompt marker ``[demo:<world session id>]`` selects the session.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

import prakta_sdk
from prakta_demo.world import load

_MARKER_RE = re.compile(r"^\[demo:([A-Za-z0-9_-]+)\]\s*")
_REPLAY_DELAY = 0.01


def _marker_id(prompt: str) -> str:
    match = _MARKER_RE.match(prompt)
    return match.group(1) if match else ""


def _strip_marker(prompt: str) -> str:
    return _MARKER_RE.sub("", prompt, count=1)


def render_report(report: Sequence[Mapping[str, Any]]) -> str:
    """The session report as markdown lines: ``**label** text`` per item."""
    return "\n".join(
        f"**{item['label']}** {item['text']}" if item.get("label") else str(item["text"])
        for item in report
    )


class DemoRun(prakta_sdk.BufferedRun):
    """One replayed session; the world events are emitted by a background task."""

    def __init__(
        self,
        session: dict[str, Any],
        *,
        delay: float = _REPLAY_DELAY,
        end_gate: asyncio.Event | None = None,
    ) -> None:
        super().__init__()
        self._session = session
        self._delay = delay
        self._end_gate = end_gate
        self._task: asyncio.Task[None] | None = None
        self.at_gate = False

    def settled(self) -> bool:
        """Done replaying, or waiting for :meth:`DemoWorker.release`."""
        return self._task is None or self._task.done() or self.at_gate

    def begin(self) -> None:
        self._task = asyncio.create_task(self._replay(), name=f"demo-replay-{self.session_id}")

    async def _pace(self) -> None:
        await asyncio.sleep(self._delay)

    async def _replay(self) -> None:
        try:
            await self._replay_events()
        except asyncio.CancelledError:
            self.emit(prakta_sdk.Ended(failure="interrupted", message="stopped"))
            self.finish()
            raise

    async def _replay_events(self) -> None:
        call = 0
        for recorded in self._session.get("events", []):
            kind = recorded.get("kind")
            if kind == "say":
                await self._pace()
                self.emit(prakta_sdk.Said(text=str(recorded["text"])))
            elif kind == "tool":
                steps = recorded.get("steps") or [recorded]
                for step in steps:
                    call += 1
                    call_id = f"demo-tool-{call}"
                    name = str(step.get("tool") or "Tool")
                    await self._pace()
                    self.emit(
                        prakta_sdk.Tool(
                            phase="start",
                            call_id=call_id,
                            name=name,
                            arg={"args": str(step.get("args") or "")},
                        )
                    )
                    await self._pace()
                    output = step.get("output")
                    self.emit(
                        prakta_sdk.Tool(
                            phase="end",
                            call_id=call_id,
                            name=name,
                            result="" if output is None else str(output),
                        )
                    )
            elif kind == "ended":
                if self._end_gate is not None:
                    self.at_gate = True
                    await self._end_gate.wait()
                    self.at_gate = False
                await self._pace()
                # No Usage event: extras.seed_usage owns the world's token
                # totals; a replay estimate would add duplicate rows (and a
                # spurious "默认 / 0 万" model line).
                report = recorded.get("report") or self._session.get("report") or []
                self.emit(prakta_sdk.Ended(final_text=render_report(report)))
            # wait / channel.in / owner.say are state transitions or inbound
            # messages, not events the owner sees from the worker.
        self.finish()

    async def say(self, text: str) -> None:
        # The demo's next-turn reply is always the same short acknowledgment.
        self.reopen()
        await self._pace()
        self.emit(prakta_sdk.Said(text="好的"))
        await self._pace()
        self.emit(prakta_sdk.Ended(final_text="好的"))
        self.finish()

    async def answer(self, ask_id: str, answer: str) -> None:
        # The replay never emits Asked, so there is nothing to answer.
        return None

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


class DemoWorker(prakta_sdk.Worker):
    """A worker that replays demo-world sessions instead of running a CLI."""

    name = "demo"

    def __init__(self, name: str = "demo", *, hold_ends: bool = False) -> None:
        super().__init__()
        self.name = name
        self.world = load()
        self.started: list[dict[str, Any]] = []
        #: With ``hold_ends`` a session's report waits for :meth:`release`,
        #: so a replay decides when each hand-back arrives.
        self.hold_ends = hold_ends
        self._gates: dict[str, asyncio.Event] = {}
        self.runs: list[DemoRun] = []
        canned = self.world.get("canned_replies") or {}
        world_id = next((w for w, n in WORKER_NAMES.items() if n == name), name)
        self.canned = str(canned.get(world_id) or "好的")

    def settled(self) -> bool:
        return all(run.settled() for run in self.runs)

    def release(self, demo_id: str) -> None:
        """Let the held session ``demo_id`` end (and hand its report back)."""
        self._gates.setdefault(demo_id, asyncio.Event()).set()

    def _gate(self, demo_id: str) -> asyncio.Event | None:
        return self._gates.setdefault(demo_id, asyncio.Event()) if self.hold_ends else None

    def _session(self, demo_id: str) -> dict[str, Any]:
        for session in self.world.get("worker_sessions", []):
            if session.get("id") == demo_id:
                return session
        raise KeyError(f"no demo worker session {demo_id!r}")

    def _session_for(self, demo_id: str, where: str) -> dict[str, Any]:
        """Pick the world session: an explicit marker wins; otherwise the
        worker of this instance whose branch matches the worktree directory.
        Seeded prompts carry no marker, so it never reaches stored text."""
        if demo_id:
            return self._session(demo_id)
        branch = os.path.basename(os.path.normpath(where))
        candidates = [
            s
            for s in self.world.get("worker_sessions", [])
            if s.get("branch") == branch
            and WORKER_NAMES.get(str(s.get("worker") or ""), "") == self.name
        ]
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            return candidates[0]
        return self._canned_session()

    def models(self) -> Sequence[prakta_sdk.ModelInfo]:
        return (prakta_sdk.ModelInfo("demo", name="Demo replay", default=True),)

    async def check(self, machine: prakta_sdk.Machine) -> prakta_sdk.CheckResult:
        return prakta_sdk.CheckResult(installed=True, version="1.0", logged_in=True)

    async def found(self, machine: prakta_sdk.Machine) -> Sequence[prakta_sdk.TerminalSession]:
        return ()

    async def start(
        self,
        machine: prakta_sdk.Machine,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None = None,
    ) -> prakta_sdk.Run:
        demo_id = _marker_id(prompt)
        session = self._session_for(demo_id, where)
        world_id = str(session.get("id") or demo_id or "")
        self.started.append(
            {
                "where": where,
                "prompt": _strip_marker(prompt),
                "model": model,
                "read_only": read_only,
                "demo_session": world_id,
            }
        )
        run = DemoRun(session, end_gate=self._gate(world_id) if world_id else None)
        run.session_id = world_id or f"demo-{len(self.runs) + 1}"
        run.begin()  # name uses session id set above
        self.runs.append(run)
        return run

    def _canned_session(self) -> dict[str, Any]:
        """A session started after seeding: it answers with the canned reply."""
        return {
            "events": [
                {"kind": "say", "text": self.canned},
                {"kind": "ended", "report": [{"label": "", "text": self.canned}]},
            ]
        }

    async def attach(
        self,
        machine: prakta_sdk.Machine,
        run_id: str,
        after_line: int = 0,
        *,
        state: Mapping[str, Any] | None = None,
    ) -> prakta_sdk.Run:
        # Run.state() persists only the engine session id, which is the demo id.
        demo_id = str((state or {}).get("session_id") or "")
        try:
            session = self._session(demo_id) if demo_id else {}
        except KeyError:
            session = {}
        # A resumed session (the server restarted) has replayed already: it
        # comes back idle, answering what it is told next.
        run = DemoRun({"events": []} if session else {})
        run.id = run_id
        run.session_id = demo_id
        run.begin()
        return run


#: World worker ids -> the real worker names the demo replays under.
WORKER_NAMES = {"cc": "claude_code", "codex": "codex", "noeta": "noeta"}


def demo_workers(*, hold_ends: bool = False) -> dict[str, DemoWorker]:
    """One replaying worker per real worker name, keyed by world worker id."""
    return {wid: DemoWorker(name, hold_ends=hold_ends) for wid, name in WORKER_NAMES.items()}
