"""Recorded daemon <-> server traffic validates against ``schemas/machine.yaml``.

A recording proxy sits between a real daemon and the in-process server while
every protocol method is exercised; each frame is then checked against the
def ``x-methods`` / ``x-events`` name for it.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve

from prakta.machines import MachineError, Machines
from tests.server.machines.harness import ServerHarness, start_daemon

SCHEMA = yaml.safe_load((Path(__file__).parents[3] / "schemas" / "machine.yaml").read_text())
ENVELOPES = {
    "hello": "Hello",
    "hello.ok": "HelloOk",
    "hello.error": "HelloError",
    "request": "Request",
    "response": "Response",
    "event": "Event",
    "ping": "Ping",
    "pong": "Pong",
}


def validate(def_name: str, value: Any) -> None:
    schema = {"$schema": SCHEMA["$schema"], "$defs": SCHEMA["$defs"], "$ref": f"#/$defs/{def_name}"}
    jsonschema.Draft202012Validator(schema).validate(value)


class Recorder:
    """A WebSocket proxy that records every frame in both directions."""

    def __init__(self, upstream: str) -> None:
        self.upstream = upstream
        self.frames: list[tuple[str, dict[str, Any]]] = []
        self.url = ""

    async def handler(self, daemon_side: ServerConnection) -> None:
        async with connect(self.upstream, max_size=None) as server_side:

            async def pump(source: Any, sink: Any, direction: str) -> None:
                async for message in source:
                    self.frames.append((direction, json.loads(message)))
                    await sink.send(message)

            tasks = [
                asyncio.create_task(pump(daemon_side, server_side, "daemon")),
                asyncio.create_task(pump(server_side, daemon_side, "server")),
            ]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                task.cancel()


@pytest.fixture
async def recorder(server: ServerHarness) -> AsyncIterator[Recorder]:
    recorder = Recorder(server.url.replace("http://", "ws://") + "/machine/ws")
    async with serve(recorder.handler, "127.0.0.1", 0, max_size=None) as proxy:
        port = next(iter(proxy.sockets)).getsockname()[1]
        recorder.url = f"http://127.0.0.1:{port}"
        yield recorder


async def exercise(machines: Machines, machine_id: str, home: Path) -> None:
    handle = await machines.get(machine_id)
    script = "import sys\nfor line in sys.stdin:\n    print(line.strip(), flush=True)\n"
    process = await handle.spawn([sys.executable, "-c", script], cwd=str(home))
    await process.write("one\n")
    await process.write(b"two\n")
    lines = process.lines()
    async for line in lines:
        if line.text == "two":
            break
    await lines.aclose()  # -> process.unsubscribe
    await (await handle.reattach(process.id)).info()
    await handle.list_processes()
    await process.close_stdin()
    await process.wait()
    async for _ in process.lines():
        pass
    sleeper = await handle.spawn(["sleep", "30"], stdin=False)
    await sleeper.stop(grace=1)

    await handle.write_file(f"{home}/f.txt", "text")
    await handle.read_file(f"{home}/f.txt")
    await handle.write_bytes(f"{home}/b.bin", b"\x00\x01")
    await handle.read_bytes(f"{home}/b.bin")
    await handle.list_dir(str(home))
    await handle.exists(f"{home}/f.txt")
    await handle.stat(f"{home}/f.txt")
    await handle.stat(f"{home}/missing")
    await handle.copy_file(f"{home}/f.txt", f"{home}/g.txt")
    with pytest.raises(MachineError):
        await handle.read_file(f"{home}/missing")
    await handle.git(["init", "-q", f"{home}/repo"], cwd=str(home))
    await handle.git(["status"], cwd=f"{home}/repo", timeout=30)
    await handle.find_repos(str(home), max_depth=2)
    await handle.run(["echo", "hi"], cwd=str(home), env={"X": "1"}, timeout=10)

    terminal = await handle.open_terminal(str(home), cols=80, rows=24, argv=["/bin/sh"])
    await terminal.resize(100, 30)
    await terminal.write("echo pty-ok\n")
    async with asyncio.timeout(30):
        text = ""
        async for chunk in terminal.output():
            text += chunk
            if "pty-ok\r\n" in text.split("echo pty-ok", 1)[-1]:
                break
    await terminal.close()
    async with asyncio.timeout(30):
        async for _ in terminal.output(after=len(text)):
            pass


async def test_traffic_matches_schema(
    tmp_path: Path, machines: Machines, server: ServerHarness, recorder: Recorder
) -> None:
    machines.heartbeat_interval = 1
    daemon = await start_daemon(machines, server, tmp_path / "home", url=recorder.url)
    try:
        await exercise(machines, daemon.machine_id, daemon.home)
        await asyncio.sleep(1.5)  # a heartbeat, and the fire-and-forget unsubscribe
    finally:
        await daemon.stop()
        daemon.cleanup()

    methods: dict[str, str] = {}
    seen_methods: set[str] = set()
    seen_events: set[str] = set()
    for direction, frame in recorder.frames:
        kind = frame["kind"]
        validate(ENVELOPES[kind], frame)
        if kind == "request":
            assert direction == "server"
            methods[frame["id"]] = frame["method"]
            seen_methods.add(frame["method"])
            validate(SCHEMA["x-methods"][frame["method"]]["params"], frame.get("params", {}))
        elif kind == "response":
            assert direction == "daemon"
            if frame["ok"]:
                validate(SCHEMA["x-methods"][methods[frame["id"]]]["result"], frame["result"])
            else:
                validate("Error", frame["error"])
        elif kind == "event":
            assert direction == "daemon"
            seen_events.add(frame["event"])
            payload = {k: v for k, v in frame.items() if k not in ("kind", "event")}
            validate(SCHEMA["x-events"][frame["event"]], payload)

    assert seen_methods == set(SCHEMA["x-methods"])
    assert seen_methods == set(SCHEMA["$defs"]["Request"]["properties"]["method"]["enum"])
    assert seen_events == set(SCHEMA["x-events"])
    assert seen_events == set(SCHEMA["$defs"]["Event"]["properties"]["event"]["enum"])


def test_schema_tables_name_real_defs() -> None:
    defs = SCHEMA["$defs"]
    for method, pair in SCHEMA["x-methods"].items():
        assert pair["params"] in defs and pair["result"] in defs, method
    for event, name in SCHEMA["x-events"].items():
        assert name in defs, event
