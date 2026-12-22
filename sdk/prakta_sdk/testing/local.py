"""A :class:`~prakta_sdk.Machine` on this host for tests and local tools."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from ..machine import FileEntry, GitResult, Line, MachineInfo

#: The longest output line kept whole (Claude Code can print very long lines).
LINE_LIMIT = 64 * 1024 * 1024


class LocalProcess:
    """A subprocess in its own process group with its output spooled to
    ``<spool>/<id>.lines`` (one JSON object per output line)."""

    def __init__(self, process_id: str, proc: asyncio.subprocess.Process, spool: Path) -> None:
        self.id = process_id
        self.pid = proc.pid
        self._proc = proc
        self._spool = spool
        self._lines: list[Line] = []
        self._changed = asyncio.Event()
        self._stdin_closed = proc.stdin is None
        self._pumps = [
            asyncio.create_task(self._pump(proc.stdout, "stdout")),
            asyncio.create_task(self._pump(proc.stderr, "stderr")),
        ]
        self._done = asyncio.create_task(self._finish())
        self.exit_code: int | None = None

    async def _pump(self, stream: asyncio.StreamReader | None, name: str) -> None:
        if stream is None:
            return
        with self._spool.open("a", encoding="utf-8") as spool:
            while True:
                try:
                    raw = await stream.readline()
                except (ValueError, asyncio.LimitOverrunError):
                    raw = await stream.read(LINE_LIMIT)
                if not raw:
                    return
                line = Line(len(self._lines) + 1, raw.decode("utf-8", "replace").rstrip("\n"), name)
                self._lines.append(line)
                spool.write(json.dumps({"no": line.no, "stream": name, "text": line.text}) + "\n")
                spool.flush()
                self._wake()

    async def _finish(self) -> None:
        await asyncio.gather(*self._pumps)
        self.exit_code = await self._proc.wait()
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    @property
    def running(self) -> bool:
        return not self._done.done()

    async def write(self, data: bytes | str) -> None:
        if self._proc.stdin is None or self._stdin_closed:
            raise RuntimeError("stdin is closed")
        self._proc.stdin.write(data.encode() if isinstance(data, str) else data)
        await self._proc.stdin.drain()

    async def close_stdin(self) -> None:
        if self._proc.stdin is None or self._stdin_closed:
            return
        self._stdin_closed = True
        self._proc.stdin.close()
        with contextlib.suppress(ConnectionError):
            await self._proc.stdin.wait_closed()

    async def lines(self, after_line: int = 0) -> AsyncIterator[Line]:
        position = after_line
        while True:
            while position < len(self._lines):
                position += 1
                yield self._lines[position - 1]
            if self._done.done():
                return
            await self._changed.wait()

    async def stop(self, grace: float = 10.0) -> None:
        """SIGTERM the process group, SIGKILL after ``grace`` seconds."""
        self._signal(signal.SIGTERM)
        try:
            await asyncio.wait_for(asyncio.shield(self._done), grace)
        except TimeoutError:
            self._signal(signal.SIGKILL)
            await self._done
        else:
            self._signal(signal.SIGKILL)  # stragglers left in the group

    def _signal(self, sig: signal.Signals) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.pid, sig)

    async def wait(self) -> int:
        await asyncio.shield(self._done)
        assert self.exit_code is not None
        return self.exit_code


class LocalMachine:
    """Implements :class:`prakta_sdk.Machine` with real local subprocesses.

    ``home`` is what workers treat as the machine user's home directory
    (isolate it in tests); spawned processes see the test process's
    environment with ``env`` laid over it, as on a daemon.
    """

    def __init__(
        self,
        spool_dir: str | os.PathLike[str],
        *,
        machine_id: str = "local",
        home: str = "",
        claude_config_dir: str = "",
        env: dict[str, str] | None = None,
    ) -> None:
        self.id = machine_id
        self.spool_dir = Path(spool_dir)
        self.spool_dir.mkdir(parents=True, exist_ok=True)
        self.base_env = dict(env) if env is not None else dict(os.environ)
        self.info = MachineInfo(
            id=machine_id,
            name=machine_id,
            daemon_version="local",
            info={"home": home or os.path.expanduser("~")},
            claude_config_dir=claude_config_dir,
        )
        self.processes: dict[str, LocalProcess] = {}
        self.spawned: list[tuple[list[str], str | None, dict[str, str]]] = []

    async def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        *,
        stdin: bool = True,
    ) -> LocalProcess:
        self.spawned.append((list(argv), cwd, dict(env or {})))
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env={**self.base_env, **(env or {})},
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=LINE_LIMIT,
        )
        process_id = uuid.uuid4().hex[:12]
        process = LocalProcess(process_id, proc, self.spool_dir / f"{process_id}.lines")
        self.processes[process_id] = process
        return process

    async def reattach(self, process_id: str) -> LocalProcess:
        try:
            return self.processes[process_id]
        except KeyError:
            raise KeyError(f"no process {process_id}") from None

    async def read_file(self, path: str) -> str:
        return await asyncio.to_thread(Path(path).read_text, encoding="utf-8")

    async def write_file(self, path: str, content: str) -> None:
        def write() -> None:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:6]}")
            temp.write_text(content, encoding="utf-8")
            temp.replace(target)

        await asyncio.to_thread(write)

    async def list_dir(self, path: str) -> list[FileEntry]:
        def listing() -> list[FileEntry]:
            entries = []
            for child in sorted(Path(path).iterdir()):
                stat = child.stat()
                entries.append(
                    FileEntry(child.name, str(child), child.is_dir(), stat.st_size, stat.st_mtime)
                )
            return entries

        return await asyncio.to_thread(listing)

    async def exists(self, path: str) -> bool:
        return Path(path).exists()

    async def git(self, args: Sequence[str], cwd: str) -> GitResult:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()
        return GitResult(proc.returncode or 0, out.decode(), err.decode())
