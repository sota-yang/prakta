"""The machines block against a real daemon process (tmp HOME) over a real socket."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import stat
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from prakta.machines import MachineError, MachineHandle, MachineOffline, Machines
from prakta.server_cli import local_join
from prakta_sdk import Line, Machine
from tests.server.machines.harness import DaemonHarness, ServerHarness, start_daemon

ECHO = (
    "import sys\n"
    "print('ready', flush=True)\n"
    "for line in sys.stdin:\n"
    "    print('got ' + line.strip(), flush=True)\n"
    "print('bye', file=sys.stderr, flush=True)\n"
)


async def take(lines: AsyncIterator[Line], count: int, timeout: float = 15) -> list[Line]:
    async def collect() -> list[Line]:
        out: list[Line] = []
        async for line in lines:
            out.append(line)
            if len(out) == count:
                break
        return out

    return await asyncio.wait_for(collect(), timeout)


async def drain(lines: AsyncIterator[Line], timeout: float = 15) -> list[Line]:
    async def collect() -> list[Line]:
        return [line async for line in lines]

    return await asyncio.wait_for(collect(), timeout)


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


# ---------------------------------------------------------------- registry


async def test_join_registers_and_connects(
    machines: Machines, daemon: DaemonHarness, handle: MachineHandle
) -> None:
    [machine] = await machines.list_machines()
    assert machine["id"] == daemon.machine_id
    assert machine["status"] == "online"
    assert machine["service_version"]
    assert machine["home"] == str(daemon.home)
    assert machine["hostname"]
    assert machine["projects_root"] == "~/prakta-projects"
    assert machine["claude_config_dir"] == "~/.claude"
    assert machine["heartbeat_at"]

    credentials = daemon.home / ".prakta" / "machine" / "credentials.json"
    assert stat.S_IMODE(credentials.stat().st_mode) == 0o600
    assert isinstance(handle, Machine)
    assert handle.info.claude_config_dir == "~/.claude"
    assert handle.expand("~/x") == f"{daemon.home}/x"


async def test_join_command_and_token_hash(machines: Machines) -> None:
    created = await machines.create_machine(server_url="http://h:1", name="Mac Studio")
    assert created["id"] == "mac-studio"
    assert created["status"] == "connecting"
    assert created["join_command"] == f"prakta-machine join http://h:1 {created['join_token']}"
    async with machines.db.connection() as conn:
        cur = await conn.execute("SELECT token_hash FROM prakta.machines")
        rows = await cur.fetchall()
    assert created["join_token"] not in str(rows)


async def test_bad_token_is_rejected(tmp_path: Path, server: ServerHarness) -> None:
    daemon = DaemonHarness(tmp_path, server.url)
    code, out = await daemon.cli("join", server.url, "not-a-real-token")
    assert code == 3, out
    assert not (tmp_path / ".prakta" / "machine" / "credentials.json").exists()


async def test_expired_unused_token_is_rejected(tmp_path: Path, machines: Machines, server) -> None:
    created = await machines.create_machine(server_url=server.url, expires_in_seconds=1)
    await asyncio.sleep(1.2)
    code, out = await DaemonHarness(tmp_path, server.url).cli(
        "join", server.url, created["join_token"]
    )
    assert code == 3, out


async def test_settings_and_offline(machines: Machines, daemon: DaemonHarness) -> None:
    updated = await machines.update_machine(
        daemon.machine_id, name="Dev box", projects_dir="~/code", claude_config_dir="~/.cc"
    )
    assert (updated["name"], updated["projects_root"], updated["claude_config_dir"]) == (
        "Dev box",
        "~/code",
        "~/.cc",
    )
    await daemon.stop()
    for _ in range(100):
        if not machines.is_connected(daemon.machine_id):
            break
        await asyncio.sleep(0.05)
    assert (await machines.get_machine(daemon.machine_id))["status"] == "offline"
    with pytest.raises(MachineOffline):
        await machines.get(daemon.machine_id)
    with pytest.raises(KeyError):
        await machines.get("nope")


async def test_ensure_local_join_rotates_main_token(machines: Machines) -> None:
    first = await machines.ensure_local_join("http://127.0.0.1:7820")
    second = await machines.ensure_local_join("http://127.0.0.1:7820")
    assert first["machine_id"] == second["machine_id"] == "main"
    assert first["token"] != second["token"]
    [main] = await machines.list_machines()
    assert main["is_main"] is True
    assert main["name"] == "开发机"


# --------------------------------------------------------------- processes


async def test_spawn_stdin_output_wait(handle: MachineHandle) -> None:
    process = await handle.spawn([sys.executable, "-c", ECHO])
    lines = process.lines()
    assert [line.text for line in await take(lines, 1)] == ["ready"]
    await process.write("hello\n")
    await process.write(b"world\n")
    assert [line.text for line in await take(lines, 2)] == ["got hello", "got world"]
    await process.close_stdin()
    assert await asyncio.wait_for(process.wait(), 15) == 0
    rest = await drain(lines)
    assert [(line.text, line.stream) for line in rest] == [("bye", "stderr")]

    replay = await drain(process.lines(after_line=1))
    assert [line.no for line in replay] == [2, 3, 4]


async def test_spawn_without_stdin_and_env_overlay(handle: MachineHandle, daemon) -> None:
    process = await handle.spawn(
        ["sh", "-c", 'echo "$PRAKTA_X:$HOME"; cat'],
        cwd="~",
        env={"PRAKTA_X": "overlay"},
        stdin=False,
    )
    assert [line.text for line in await drain(process.lines())] == [f"overlay:{daemon.home}"]
    assert await process.wait() == 0
    with pytest.raises(MachineError) as raised:
        await process.write("x")
    assert raised.value.code in ("bad_request", "process_dead")


async def test_missing_executable_fails_to_spawn(handle: MachineHandle) -> None:
    with pytest.raises(MachineError) as raised:
        await handle.spawn(["definitely-not-installed-xyz"])
    assert raised.value.code == "spawn_failed"
    with pytest.raises(MachineError) as raised:
        await handle.run(["definitely-not-installed-xyz"])
    assert raised.value.code == "spawn_failed"


async def test_long_line(handle: MachineHandle) -> None:
    size = 64 * 1024 * 1024 - 1
    process = await handle.spawn(
        [sys.executable, "-c", f"import sys; sys.stdout.write('x' * {size} + '\\nend\\n')"],
        stdin=False,
    )
    lines = await drain(process.lines(), timeout=120)
    assert [len(line.text) for line in lines] == [size, 3]


async def test_resume_after_reconnect(
    handle: MachineHandle, server: ServerHarness, machines: Machines, daemon: DaemonHarness
) -> None:
    script = "import time\nfor i in range(1, 41):\n    print(i, flush=True)\n    time.sleep(0.05)\n"
    process = await handle.spawn([sys.executable, "-c", script], stdin=False)
    lines = process.lines()
    first = await take(lines, 5)

    await server.stop()
    await asyncio.sleep(0.5)
    await server.start()

    rest = await drain(lines, timeout=30)
    numbers = [line.no for line in first + rest]
    assert numbers == list(range(1, 41))
    assert [line.text for line in first + rest] == [str(i) for i in range(1, 41)]
    assert machines.is_connected(daemon.machine_id)
    assert [line.text for line in await drain(process.lines(after_line=38))] == ["39", "40"]


async def test_stop_kills_the_process_group(handle: MachineHandle) -> None:
    process = await handle.spawn(["sh", "-c", "sleep 300 & echo $!; wait"], stdin=False)
    [child] = await take(process.lines(), 1)
    await process.stop(grace=5)
    assert await process.wait() == 128 + signal.SIGTERM
    for _ in range(50):
        if gone(int(child.text)):
            break
        await asyncio.sleep(0.05)
    assert gone(int(child.text))


async def test_stop_escalates_to_sigkill(handle: MachineHandle) -> None:
    process = await handle.spawn(
        ["sh", "-c", "trap '' TERM; echo ready; while true; do sleep 0.1; done"], stdin=False
    )
    await take(process.lines(), 1)
    await asyncio.wait_for(process.stop(grace=0.5), 15)
    assert await process.wait() == 128 + signal.SIGKILL


async def test_runs_survive_daemon_restart(
    machines: Machines, daemon: DaemonHarness, handle: MachineHandle
) -> None:
    process = await handle.spawn([sys.executable, "-c", ECHO])
    lines = process.lines()
    await take(lines, 1)
    await process.write("before\n")
    assert [line.text for line in await take(lines, 1)] == ["got before"]

    await daemon.stop(signal.SIGKILL)
    for _ in range(100):
        if not machines.is_connected(daemon.machine_id):
            break
        await asyncio.sleep(0.05)
    await daemon.start()
    await machines.wait_connection(daemon.machine_id, timeout=15)

    again = await (await machines.get(daemon.machine_id)).reattach(process.id)
    info = await again.info()
    assert info["running"] is True and info["last_line"] == 2
    assert [p["process_id"] for p in await machines.list_processes(daemon.machine_id)] == [
        process.id
    ]
    await again.write("after\n")
    assert [line.text for line in await take(lines, 1)] == ["got after"]
    await again.close_stdin()
    assert await asyncio.wait_for(again.wait(), 15) == 0
    assert [line.text for line in await drain(again.lines())] == [
        "ready",
        "got before",
        "got after",
        "bye",
    ]


async def test_connect_listener_can_rpc_before_serve_awaited(
    machines: Machines, daemon: DaemonHarness
) -> None:
    """Regression: connect listeners run after the frame reader is up, so an
    RPC they issue (e.g. workers re-attach) gets a response instead of
    deadlocking until the request timeout."""
    reached: asyncio.Event = asyncio.Event()

    async def listener(machine_id: str) -> None:
        handle = await machines.get(machine_id)
        result = await handle.run(["true"], cwd=str(daemon.home), timeout=10)
        assert result.code == 0
        reached.set()

    machines.add_connect_listener(listener)

    await daemon.stop(signal.SIGTERM)
    for _ in range(100):
        if not machines.is_connected(daemon.machine_id):
            break
        await asyncio.sleep(0.05)
    await daemon.start()
    await machines.wait_connection(daemon.machine_id, timeout=15)
    await asyncio.wait_for(reached.wait(), timeout=15)


# ------------------------------------------------------------ files and git


async def test_file_operations(handle: MachineHandle, daemon: DaemonHarness) -> None:
    root = f"{daemon.home}/work"
    await handle.write_file(f"{root}/a/b.txt", "héllo\n")
    assert await handle.read_file(f"{root}/a/b.txt") == "héllo\n"
    assert (daemon.home / "work" / "a" / "b.txt").read_text() == "héllo\n"
    assert await handle.exists("~/work/a/b.txt")
    assert not await handle.exists(f"{root}/missing")

    await handle.write_bytes(f"{root}/bin.dat", b"\x00\xff\x10")
    assert await handle.read_bytes(f"{root}/bin.dat") == b"\x00\xff\x10"
    with pytest.raises(MachineError) as raised:
        await handle.read_file(f"{root}/bin.dat")
    assert raised.value.code == "io_error"

    entries = await handle.list_dir(root)
    assert [(e.name, e.is_dir) for e in entries] == [("a", True), ("bin.dat", False)]
    entry = await handle.stat(f"{root}/bin.dat")
    assert entry is not None and entry.size == 3
    assert await handle.stat(f"{root}/nope") is None

    os.chmod(daemon.home / "work" / "a" / "b.txt", 0o755)
    await handle.copy_file(f"{root}/a/b.txt", f"{root}/c/d.txt")
    copied = daemon.home / "work" / "c" / "d.txt"
    assert copied.read_text() == "héllo\n"
    assert stat.S_IMODE(copied.stat().st_mode) == 0o755

    with pytest.raises(MachineError) as raised:
        await handle.read_file(f"{root}/missing")
    assert raised.value.code == "not_found"
    with pytest.raises(MachineError) as raised:
        await handle.read_file("relative/path")
    assert raised.value.code == "bad_request"


async def test_git_and_repo_scan(handle: MachineHandle, daemon: DaemonHarness) -> None:
    for repo in (
        "code/app",
        "code/nested/lib",
        ".hidden/secret",
        "node_modules/pkg",
        "code/app/sub",
    ):
        result = await handle.git(["init", "-q", f"{daemon.home}/{repo}"], cwd=str(daemon.home))
        assert result.code == 0, result.stderr
    status = await handle.git(["status", "--porcelain"], cwd=f"{daemon.home}/code/app")
    assert status.code == 0
    failed = await handle.git(["rev-parse", "HEAD"], cwd=f"{daemon.home}/code/app")
    assert failed.code != 0 and failed.stderr

    repos = await handle.find_repos(str(daemon.home))
    assert repos == [f"{daemon.home}/code/app", f"{daemon.home}/code/nested/lib"]


# -------------------------------------------------------------------- pty


async def test_terminal(machines: Machines, daemon: DaemonHarness) -> None:
    terminal = await machines.open_terminal(
        daemon.machine_id, "~", cols=80, rows=24, argv=["/bin/sh"]
    )
    seen: list[str] = []

    async def read() -> None:
        async for chunk in terminal.output():
            seen.append(chunk)

    reader = asyncio.create_task(read())

    async def wait_for(text: str) -> None:
        for _ in range(200):
            if text in "".join(seen):
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"{text!r} not in {''.join(seen)!r}")

    try:
        await terminal.write("echo hi-$((1+2))\n")
        await wait_for("hi-3")
        await terminal.resize(100, 40)
        await terminal.write("stty size\n")
        await wait_for("40 100")
        await terminal.write("exit 0\n")
        await asyncio.wait_for(reader, 15)
        assert terminal.exit_code == 0
    finally:
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader


async def test_terminal_reattach_returns_scrollback(
    machines: Machines, daemon: DaemonHarness
) -> None:
    terminal = await machines.open_terminal(daemon.machine_id, "~", argv=["/bin/sh"])
    await terminal.write("echo marker-$((6*7))\n")
    attached = await machines.attach_terminal(daemon.machine_id, terminal.id)
    text = ""
    async with asyncio.timeout(15):
        async for chunk in attached.output():
            text += chunk
            if "marker-42" in text:
                break
    await terminal.close()


async def test_second_daemon_with_its_own_home(
    tmp_path: Path, machines: Machines, server: ServerHarness, daemon: DaemonHarness
) -> None:
    other = await start_daemon(machines, server, tmp_path / "other")
    try:
        statuses = {m["id"]: m["status"] for m in await machines.list_machines()}
        assert statuses == {daemon.machine_id: "online", other.machine_id: "online"}
    finally:
        await other.stop()
        other.cleanup()


async def test_local_join_command_mints_main_token(machines: Machines) -> None:
    token = await local_join("http://127.0.0.1:7820")
    [main] = await machines.list_machines()
    assert main["is_main"] and main["status"] == "connecting"
    assert len(token) == 40
