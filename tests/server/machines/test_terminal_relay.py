"""The live socket's terminal handler against a real daemon: a PTY opens
where the resolver says, echoes input, resizes, serves a second viewer its
scrollback, exits, and is closed once nobody watches."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from prakta.machines import Machines, TerminalPlace
from tests.server.machines.harness import DaemonHarness, ServerHarness, start_daemon


@pytest.fixture
async def daemon(
    tmp_path: Path, machines: Machines, server: ServerHarness
) -> AsyncIterator[DaemonHarness]:
    """A daemon whose login shell is plain sh, so no rc file talks first."""
    harness = await start_daemon(
        machines, server, tmp_path / "home", extra_env={"SHELL": "/bin/sh"}
    )
    try:
        yield harness
    finally:
        await harness.stop()
        harness.cleanup()


class Viewer:
    """One socket's side of a terminal: the frames the relay sent it."""

    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    async def send(self, frame: dict[str, Any]) -> None:
        self.frames.append(frame)

    def text(self) -> str:
        return "".join(f["data"] for f in self.frames if f["op"] == "output")

    async def wait_for(self, text: str, timeout: float = 15.0) -> None:
        async with asyncio.timeout(timeout):
            while text not in self.text():
                await asyncio.sleep(0.05)

    async def wait_exit(self, timeout: float = 15.0) -> dict[str, Any]:
        async with asyncio.timeout(timeout):
            while not any(f["op"] == "exit" for f in self.frames):
                await asyncio.sleep(0.05)
        return next(f for f in self.frames if f["op"] == "exit")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie has already been killed and only awaits reaping by its parent
    # daemon; count it as gone rather than waiting on the parent under load.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        state = stat[stat.rfind(")") + 2 :].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        return True


def place_in(daemon: DaemonHarness, cwd: Path, opened: list[str]) -> Any:
    async def resolve(terminal_id: str) -> TerminalPlace:
        if terminal_id == "conversation":
            raise LookupError("session conversation does not work on a branch")
        opened.append(terminal_id)
        return TerminalPlace(daemon.machine_id, str(cwd), env={"PS1": "$ ", "WP_MARK": "here"})

    return resolve


async def test_terminal_opens_in_place_echoes_resizes_and_exits(
    machines: Machines, daemon: DaemonHarness
) -> None:
    worktree = daemon.home / "worktree"
    worktree.mkdir()
    opened: list[str] = []
    relay = machines.terminal_relay(place_in(daemon, worktree, opened))
    first = Viewer()
    detach_first = await relay.attach("w1", first.send)
    assert first.frames[0] == {"op": "open", "topic": "terminal:w1", "cols": 120, "rows": 30}

    await relay.input("w1", "pwd; echo mark-$WP_MARK-$((1+2))\n")
    await first.wait_for("mark-here-3")
    assert str(worktree) in first.text()
    await relay.resize("w1", 100, 40)
    await relay.input("w1", "stty size\n")
    await first.wait_for("40 100")

    # A second viewer shares the shell and starts from its scrollback.
    second = Viewer()
    detach_second = await relay.attach("w1", second.send)
    assert second.frames[0]["cols"] == 100 and second.frames[0]["rows"] == 40
    await second.wait_for("mark-here-3")
    assert opened == ["w1"]

    await relay.input("w1", "exit 3\n")
    for viewer in (first, second):
        exit_frame = await viewer.wait_exit()
        assert exit_frame == {"op": "exit", "topic": "terminal:w1", "code": 3}
    assert not relay.is_open("w1")
    await detach_first()
    await detach_second()

    # The next attach opens a new shell.
    third = Viewer()
    detach_third = await relay.attach("w1", third.send)
    assert opened == ["w1", "w1"] and relay.is_open("w1")
    await detach_third()
    await relay.close_all()
    assert not relay.is_open("w1")


async def test_unwatched_terminal_is_closed_after_the_idle_time(
    machines: Machines, daemon: DaemonHarness
) -> None:
    opened: list[str] = []
    relay = machines.terminal_relay(place_in(daemon, daemon.home, opened), idle_seconds=0.3)
    viewer = Viewer()
    detach = await relay.attach("w2", viewer.send)
    await relay.input("w2", "echo pid-$$-up\n")
    await viewer.wait_for("-up")
    pid = int(re.findall(r"pid-(\d+)-up", viewer.text())[-1])
    await detach()
    # Coming back within the idle time keeps the same shell.
    again = Viewer()
    detach = await relay.attach("w2", again.send)
    await again.wait_for("-up")
    assert opened == ["w2"]
    await detach()
    # Generous bounds: under a full-suite run on a loaded shared host the
    # real daemon/PTY round-trips can stall briefly; the assertion is eventual
    # closure, not a fixed latency.
    async with asyncio.timeout(30):
        while relay.is_open("w2"):
            await asyncio.sleep(0.05)
    async with asyncio.timeout(30):
        while alive(pid):
            await asyncio.sleep(0.05)


async def test_a_place_that_cannot_open_says_why(machines: Machines, daemon: DaemonHarness) -> None:
    relay = machines.terminal_relay(place_in(daemon, daemon.home / "missing", []))
    viewer = Viewer()
    detach = await relay.attach("conversation", viewer.send)
    assert viewer.frames == [
        {
            "op": "exit",
            "topic": "terminal:conversation",
            "code": -1,
            "reason": "session conversation does not work on a branch",
        }
    ]
    await detach()
    viewer = Viewer()
    await relay.attach("w3", viewer.send)
    [frame] = viewer.frames
    assert frame["op"] == "exit" and frame["code"] == -1 and "cwd does not exist" in frame["reason"]
    await relay.input("w3", "ignored\n")
    assert not relay.is_open("w3")
