"""Runs: processes the daemon starts, spools and can find again after a restart.

Each run lives in ``~/.prakta/runs/<id>/`` and is supervised by its own
:mod:`prakta_machine.shim` process, so the daemon only reads and writes
files: ``meta.json``, ``shim.json``, ``pid.json``, ``out.log``, ``in.fifo``
and ``exit.json``. A daemon (re)start indexes every run directory it finds.

Supervisors leave the daemon's session but not its cgroup: a service manager
that kills the whole cgroup on restart kills the runs too, so a systemd unit
for the daemon needs ``KillMode=process``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import shutil
import signal
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from prakta_machine.errors import OpError
from prakta_machine.paths import resolve
from prakta_machine.spool import SpooledLine, SpoolReader

POLL_INTERVAL = 0.05
SPAWN_TIMEOUT = 10.0
#: Upper bound for one ``process.output`` batch (one longer line goes alone).
BATCH_BYTES = 512 * 1024
FRAME_DATA = b"d"
FRAME_CLOSE = b"c"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _signal_group(pgid: int, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signum)


class Run:
    """One run as the daemon sees it: indexed spool plus exit state."""

    def __init__(self, run_id: str, directory: Path) -> None:
        self.id = run_id
        self.dir = directory
        meta = _read_json(directory / "meta.json") or {}
        self.argv: list[str] = meta.get("argv", [])
        self.cwd: str | None = meta.get("cwd")
        self.stdin: bool = bool(meta.get("stdin"))
        self.created_at: float = meta.get("created_at", 0.0)
        self.reader = SpoolReader(directory / "out.log")
        self.exit: dict[str, Any] | None = None
        self.pid: int | None = None
        self.shim_pid: int | None = (_read_json(directory / "shim.json") or {}).get("pid")
        self.version = 0
        self._changed = asyncio.Event()
        self._stdin_fd: int | None = None
        self._write_lock = asyncio.Lock()

    @property
    def last_line(self) -> int:
        return self.reader.count

    @property
    def running(self) -> bool:
        return self.exit is None

    def poll(self) -> None:
        """Pick up new spool lines and the exit state."""
        if self.exit is not None:
            return
        before = self.reader.count
        if self.pid is None:
            self.pid = (_read_json(self.dir / "pid.json") or {}).get("pid")
        shim_alive = self.shim_pid is not None and _alive(self.shim_pid)
        exit_state = _read_json(self.dir / "exit.json")
        if exit_state is None and not shim_alive:
            exit_state = _read_json(self.dir / "exit.json")
            if exit_state is None:
                # The supervisor vanished without recording an exit (a crash
                # or a reboot); the run is over with an unknown status.
                exit_state = {"exit_code": -1, "signaled": False}
                _write_json(self.dir / "exit.json", exit_state)
        self.reader.refresh()
        if exit_state is not None:
            self.exit = {
                "exit_code": int(exit_state.get("exit_code", -1)),
                "signaled": bool(exit_state.get("signaled", False)),
            }
            self._close_stdin_fd()
        if self.exit is not None or self.reader.count != before:
            self._notify()

    def _notify(self) -> None:
        self.version += 1
        self._changed.set()
        self._changed = asyncio.Event()

    async def changed(self, version: int) -> None:
        """Return once anything changed after ``version`` was observed."""
        if self.version != version:
            return
        await self._changed.wait()

    def info(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "process_id": self.id,
            "argv": self.argv,
            "cwd": self.cwd,
            "running": self.running,
            "last_line": self.last_line,
            "started_at": self.created_at,
        }
        if self.pid is not None:
            out["pid"] = self.pid
        if self.exit is not None:
            out.update(self.exit)
        return out

    def read(self, first_no: int) -> list[SpooledLine]:
        return self.reader.read(first_no, BATCH_BYTES)

    async def send_frame(self, kind: bytes, payload: bytes = b"") -> None:
        if not self.stdin:
            raise OpError("bad_request", "process was spawned without stdin")
        if self.exit is not None:
            raise OpError("process_dead", "process has exited")
        async with self._write_lock:
            fd = self._open_stdin()
            frame = kind + len(payload).to_bytes(4, "big") + payload
            try:
                await asyncio.to_thread(_write_all, fd, frame)
            except OSError as exc:
                self._close_stdin_fd()
                raise OpError("process_dead", f"stdin closed: {exc}") from exc

    def _open_stdin(self) -> int:
        if self._stdin_fd is None:
            try:
                fd = os.open(self.dir / "in.fifo", os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:  # ENXIO: the supervisor is gone
                raise OpError("process_dead", f"stdin unavailable: {exc}") from exc
            os.set_blocking(fd, True)
            self._stdin_fd = fd
        return self._stdin_fd

    def _close_stdin_fd(self) -> None:
        if self._stdin_fd is not None:
            with contextlib.suppress(OSError):
                os.close(self._stdin_fd)
            self._stdin_fd = None

    def close(self) -> None:
        self._close_stdin_fd()
        self.reader.close()


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


def _resolve_executable(argv0: str, cwd: str | None, env: dict[str, str]) -> str | None:
    if os.sep in argv0:
        path = Path(cwd or ".") / argv0 if not os.path.isabs(argv0) else Path(argv0)
        return str(path) if os.access(path, os.X_OK) and path.is_file() else None
    return shutil.which(argv0, path=env.get("PATH", os.environ.get("PATH")))


class ProcessManager:
    """All runs under one runs directory, with one poll loop for spools."""

    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = runs_dir
        self.runs: dict[str, Run] = {}
        self._poller: asyncio.Task[None] | None = None
        self._reapers: set[asyncio.Task[Any]] = set()

    def load(self) -> None:
        """Index runs left on disk by an earlier daemon."""
        self.runs_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for directory in sorted(self.runs_dir.iterdir()):
            if (directory / "meta.json").is_file() and directory.name not in self.runs:
                run = Run(directory.name, directory)
                run.poll()
                self.runs[run.id] = run

    async def start(self) -> None:
        self.load()
        self._poller = asyncio.create_task(self._poll_loop())

    async def close(self) -> None:
        if self._poller is not None:
            self._poller.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poller
        for run in self.runs.values():
            run.close()

    async def _poll_loop(self) -> None:
        while True:
            for run in list(self.runs.values()):
                run.poll()
            await asyncio.sleep(POLL_INTERVAL)

    def get(self, run_id: str) -> Run:
        run = self.runs.get(run_id)
        if run is None:
            raise OpError("not_found", f"unknown process {run_id}")
        return run

    async def spawn(
        self, argv: list[str], cwd: str | None, env: dict[str, str], stdin: bool
    ) -> Run:
        if not argv or not all(isinstance(arg, str) for arg in argv):
            raise OpError("bad_request", "argv must be a non-empty list of strings")
        workdir = str(resolve(cwd)) if cwd else None
        if workdir is not None and not os.path.isdir(workdir):
            raise OpError("spawn_failed", f"cwd does not exist: {cwd}")
        child_env = {**os.environ, **env}
        if _resolve_executable(argv[0], workdir, child_env) is None:
            raise OpError("spawn_failed", f"executable not found: {argv[0]}")

        run_id = "p" + secrets.token_hex(6)
        directory = self.runs_dir / run_id
        directory.mkdir(parents=True, mode=0o700)
        _write_json(
            directory / "meta.json",
            {"argv": argv, "cwd": workdir, "stdin": stdin, "created_at": time.time()},
        )
        if stdin:
            os.mkfifo(directory / "in.fifo", 0o600)
        with open(directory / "shim.log", "wb") as log:
            shim = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "prakta_machine.shim",
                str(directory),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=log,
                env=child_env,
                start_new_session=True,
            )
        _write_json(directory / "shim.json", {"pid": shim.pid})
        reaper = asyncio.create_task(shim.wait())
        self._reapers.add(reaper)
        reaper.add_done_callback(self._reapers.discard)

        run = Run(run_id, directory)
        self.runs[run_id] = run
        deadline = time.monotonic() + SPAWN_TIMEOUT
        while run.pid is None and run.exit is None:
            if time.monotonic() > deadline:
                raise OpError("spawn_failed", "supervisor did not start the process")
            await asyncio.sleep(0.01)
            run.poll()
        if run.pid is None:
            run.reader.refresh()
            message = " ".join(line.text for line in run.read(1)) or "spawn failed"
            raise OpError("spawn_failed", message)
        return run

    async def write(self, run_id: str, data: bytes) -> None:
        await self.get(run_id).send_frame(FRAME_DATA, data)

    async def close_stdin(self, run_id: str) -> None:
        run = self.get(run_id)
        if run.exit is None:
            await run.send_frame(FRAME_CLOSE)

    async def wait(self, run_id: str) -> dict[str, Any]:
        run = self.get(run_id)
        while run.exit is None:
            await run.changed(run.version)
        return dict(run.exit)

    async def stop(self, run_id: str, grace: float) -> dict[str, Any]:
        run = self.get(run_id)
        pgid = run.pid
        if pgid is not None and _group_alive(pgid):
            _signal_group(pgid, signal.SIGTERM)
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline and _group_alive(pgid):
                await asyncio.sleep(POLL_INTERVAL)
            if _group_alive(pgid):
                _signal_group(pgid, signal.SIGKILL)
        return await self.wait(run_id)

    async def lines(self, run_id: str, after_line: int) -> AsyncIterator[list[SpooledLine]]:
        """Batches of spooled lines after ``after_line``, live until exit."""
        run = self.get(run_id)
        cursor = after_line
        while True:
            version = run.version
            if run.last_line > cursor:
                batch = run.read(cursor + 1)
                cursor = batch[-1].no
                yield batch
                continue
            if run.exit is not None:
                return
            await run.changed(version)

    def running_count(self) -> int:
        return sum(1 for run in self.runs.values() if run.running)
