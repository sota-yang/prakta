"""The files of a conversation with other people, as noeta itself reaches them.

A command of such a conversation runs in a sandbox. noeta reads and writes files
from this process, though, and not only when a tool asks: what changed on disk,
the instructions beside a file, the memory index. A command can put a link in
the way of each of them at any moment. So a file is checked once it is open, a
folder to write in is entered step by step without following links, and the
programs noeta starts to look at files run in the sandbox too.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import fcntl
import hashlib
import os
import secrets
import stat
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from noeta.backends.execenvs.local import LocalExecEnv
from noeta.backends.execenvs.sandbox import LocalSandbox
from noeta.core.execenv import FileStat, RunResult
from noeta.toolkit.sandbox import SandboxSettings

#: What is started as it is: the sandbox itself, and noeta's own scripts, which
#: handle its own files.
_AS_IT_IS = frozenset({"bwrap", "sandbox-exec", "sh", "bash", "rm"})


class ConversationSandbox(LocalSandbox):
    """noeta gives all sandboxed commands of a process one ``$TMPDIR``; here each
    conversation has its own."""

    def __init__(self, settings: SandboxSettings, root: str, *, conversation: str) -> None:
        super().__init__(settings, root)
        self._own = hashlib.sha256(conversation.encode()).hexdigest()[:16]

    def tmpdir(self) -> str:
        path = os.path.join(super().tmpdir(), self._own)
        os.makedirs(path, mode=0o700, exist_ok=True)
        return path


class FencedEnv(LocalExecEnv):
    """To it a file that ``sees`` refuses (asked with its real path) does not
    exist. It writes only below ``writes``."""

    def __init__(
        self,
        cwd: str,
        *,
        sees: Callable[[str], bool],
        writes: Sequence[str],
        sandbox: SandboxSettings | None,
        conversation: str,
    ) -> None:
        super().__init__(cwd)
        self._sees = sees
        self._writes = writes
        if sandbox is not None:
            self.sandbox = ConversationSandbox(sandbox, self.cwd, conversation=conversation)

    async def run(self, argv: Sequence[str], **how: Any) -> RunResult:
        if self.sandbox is None or os.path.basename(argv[0]) in _AS_IT_IS or self._lists(argv):
            return await super().run(argv, **how)
        if self.sandbox.unavailable() is not None:
            raise _absent(argv[0])
        confined = await self.sandbox.prepare(argv, cwd=self._abs(how.get("cwd") or self.cwd))
        try:
            env = {**(how.pop("env", None) or {}), **confined.env}
            return await super().run(confined.argv, env=env, **how)
        finally:
            await confined.close()

    def _lists(self, argv: Sequence[str]) -> bool:
        """Whether noeta looks which skills there are: often, and in folders where
        no command can leave a link."""
        if argv[0] != "find":
            return False
        where = Path(os.path.abspath(self._abs(argv[2])))
        return not any(map(where.is_relative_to, (self.cwd, os.path.realpath(self.cwd))))

    async def read_bytes(self, path: str) -> bytes:
        return await asyncio.to_thread(self._read, path, 0, -1)

    async def read_range(self, path: str, offset: int, length: int) -> bytes:
        return await asyncio.to_thread(self._read, path, max(0, offset), max(0, length))

    async def write_bytes(self, path: str, data: bytes) -> None:
        await asyncio.to_thread(self._write, path, data)

    async def stat(self, path: str) -> FileStat | None:
        return await super().stat(path) if await self._seen(path) else None

    async def stat_many(self, paths: Sequence[str]) -> list[FileStat | None]:
        found = await super().stat_many(paths)
        return [
            one if one is not None and await self._seen(path) else None
            for path, one in zip(paths, found, strict=True)
        ]

    async def _seen(self, path: str) -> bool:
        return self._sees(await self.realpath(path))

    def _open(self, target: str) -> int:
        # Without blocking: a FIFO would hold the thread until somebody writes.
        fd = os.open(target, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if not self._sees(_path_of(fd)):
                raise _absent(target)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(f"{target} is not a regular file")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _read(self, path: str, offset: int, length: int) -> bytes:
        with os.fdopen(self._open(self._abs(path)), "rb") as file:
            file.seek(offset)
            return file.read(length)

    def _write(self, path: str, data: bytes) -> None:
        """Whole or not at all."""
        real = Path(os.path.realpath(self._abs(path)))
        folder = self._enter(real.parent)
        made = f".prakta-{secrets.token_hex(8)}.tmp"
        try:
            mode = None
            with contextlib.suppress(FileNotFoundError):
                there = os.stat(real.name, dir_fd=folder, follow_symlinks=False).st_mode
                if stat.S_ISREG(there):
                    mode = stat.S_IMODE(there)
            fd = os.open(made, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
                    if mode is not None:
                        os.fchmod(file.fileno(), mode)
                os.replace(made, real.name, src_dir_fd=folder, dst_dir_fd=folder)
            except BaseException:
                os.unlink(made, dir_fd=folder)
                raise
        finally:
            os.close(folder)

    def _enter(self, real: Path) -> int:
        """The folder ``real``, made where it is missing, below one that may be
        written. Nobody but Prakta can replace that one or what it is in."""
        for root in map(Path, map(os.path.realpath, self._writes)):
            if real.is_relative_to(root):
                break
        else:
            raise _absent(str(real))
        root.mkdir(parents=True, exist_ok=True)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        folder = os.open(root, flags)
        try:
            for name in real.relative_to(root).parts:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, dir_fd=folder)
                below = os.open(name, flags, dir_fd=folder)
                os.close(folder)
                folder = below
        except BaseException:
            os.close(folder)
            raise
        return folder


def _path_of(fd: int) -> str:
    """Where an open file really is."""
    if get_path := getattr(fcntl, "F_GETPATH", None):  # macOS
        return os.fsdecode(fcntl.fcntl(fd, get_path, bytes(1024)).rstrip(b"\0"))
    return os.readlink(f"/proc/self/fd/{fd}")


def _absent(path: str) -> FileNotFoundError:
    return FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
