"""A real ``prakta-machine`` daemon (own HOME) dialing an in-process server.

Fixtures here are shared by the machines and projects tests; a conftest
imports them by name.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import socket
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import psycopg
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute

from prakta.db import Database
from prakta.live import Live
from prakta.machines import WS_PATH, MachineHandle, MachineOffline, Machines

WS_MAX_SIZE = 256 * 1024 * 1024


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ServerHarness:
    """uvicorn serving only the daemon endpoint; can stop and start on one port."""

    def __init__(self, machines: Machines) -> None:
        self.machines = machines
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        app = Starlette(routes=[WebSocketRoute(WS_PATH, self.machines.websocket_endpoint)])
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            lifespan="off",
            ws_max_size=WS_MAX_SIZE,
        )
        self._server = uvicorn.Server(config)
        self._task = asyncio.create_task(self._server.serve())
        while not self._server.started:
            assert not self._task.done(), "uvicorn exited during startup"
            await asyncio.sleep(0.01)

    async def stop(self) -> None:
        await self.machines.stop()
        if self._server is not None and self._task is not None:
            self._server.should_exit = True
            await self._task
            self._server = self._task = None


class DaemonHarness:
    """One daemon process with an isolated HOME."""

    def __init__(
        self,
        home: Path,
        server_url: str,
        path_prefix: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.home = home
        self.server_url = server_url
        self.machine_id = ""
        self.process: asyncio.subprocess.Process | None = None
        self.env = {
            "HOME": str(home),
            "PATH": os.pathsep.join(
                [*([str(path_prefix)] if path_prefix else []), os.environ.get("PATH", "")]
            ),
            "LANG": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            **(extra_env or {}),
        }

    async def cli(self, *args: str) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "prakta_machine",
            *args,
            env=self.env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await proc.communicate()
        assert proc.returncode is not None
        return proc.returncode, out.decode()

    async def join(self, machines: Machines, machine_id: str, token: str) -> None:
        """Join as ``machine_id``, run, and wait for the connection."""
        code, out = await self.cli("join", self.server_url, token)
        assert code == 0, out
        # `join` tries its token over a connection of its own; without this the
        # one waited for below could still be that one, about to go.
        async with asyncio.timeout(15):
            while machines.is_connected(machine_id):
                await asyncio.sleep(0.01)
        self.machine_id = machine_id
        await self.start()
        try:
            await machines.wait_connection(machine_id, timeout=15)
        except MachineOffline:
            await self.stop()
            raise AssertionError(f"daemon did not connect:\n{self.log()}") from None

    async def start(self) -> None:
        log = open(self.home / "daemon.log", "ab")
        self.process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "prakta_machine",
            "run",
            env=self.env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=log,
            stderr=log,
        )
        log.close()

    async def stop(self, signum: int = signal.SIGTERM) -> None:
        if self.process is not None and self.process.returncode is None:
            self.process.send_signal(signum)
            await self.process.wait()
        self.process = None

    def log(self) -> str:
        path = self.home / "daemon.log"
        return path.read_text(errors="replace") if path.exists() else ""

    def cleanup(self) -> None:
        """Kill every run (supervisor and process group) the daemon left behind."""
        runs = self.home / ".prakta" / "runs"
        if not runs.is_dir():
            return
        for run in runs.iterdir():
            for name, kill in (("pid.json", os.killpg), ("shim.json", os.kill)):
                with contextlib.suppress(OSError, ValueError, KeyError):
                    kill(json.loads((run / name).read_text())["pid"], signal.SIGKILL)


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    async with await psycopg.AsyncConnection.connect(database_url) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.commit()
    database = Database(database_url, min_size=1, max_size=5)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@pytest.fixture
async def machines(db: Database) -> AsyncIterator[Machines]:
    hub = Machines(db, Live(db))
    yield hub
    await hub.stop()


@pytest.fixture
async def server(machines: Machines) -> AsyncIterator[ServerHarness]:
    harness = ServerHarness(machines)
    await harness.start()
    yield harness
    await harness.stop()


async def start_daemon(
    machines: Machines,
    server: ServerHarness,
    home: Path,
    path_prefix: Path | None = None,
    url: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> DaemonHarness:
    """Join and run a daemon; ``url`` overrides the server URL it dials."""
    home.mkdir(parents=True, exist_ok=True)
    url = url or server.url
    created = await machines.create_machine(server_url=url, name="test box")
    daemon = DaemonHarness(home, url, path_prefix, extra_env)
    await daemon.join(machines, created["id"], created["join_token"])
    return daemon


@pytest.fixture
async def daemon(
    tmp_path: Path, machines: Machines, server: ServerHarness
) -> AsyncIterator[DaemonHarness]:
    harness = await start_daemon(machines, server, tmp_path / "home")
    try:
        yield harness
    finally:
        await harness.stop()
        harness.cleanup()


@pytest.fixture
async def handle(machines: Machines, daemon: DaemonHarness) -> MachineHandle:
    return await machines.get(daemon.machine_id)
