"""The files of a conversation with other people, as noeta itself reaches them.

A command of such a conversation runs in a sandbox. noeta reads and writes files
from this process, though, and not only when a tool asks: what changed on disk,
the instructions beside a file, the memory index. A command can put a link in
the way of each of them, so every file is checked once it is open.
"""

from __future__ import annotations

import asyncio
import errno
import fcntl
import os
import secrets
import stat
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from noeta.backends.execenvs.local import LocalExecEnv
from noeta.core.execenv import FileStat


class FencedEnv(LocalExecEnv):
    """To it a file that ``sees`` refuses (asked with its real path) does not
    exist."""

    def __init__(self, cwd: str, *, sees: Callable[[str], bool], sandbox: Any) -> None:
        super().__init__(cwd, sandbox=sandbox)
        self._sees = sees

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

    def _open(self, target: str, flags: int) -> int:
        # Without blocking: a FIFO would hold the thread until somebody writes.
        fd = os.open(target, flags | os.O_NONBLOCK | os.O_CLOEXEC)
        if self._sees(_path_of(fd)):
            return fd
        os.close(fd)
        raise _absent(target)

    def _read(self, path: str, offset: int, length: int) -> bytes:
        target = os.path.join(self.cwd, path)
        with os.fdopen(self._open(target, os.O_RDONLY), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise OSError(f"{target} is not a regular file")
            file.seek(offset)
            return file.read(length)

    def _write(self, path: str, data: bytes) -> None:
        """Whole or not at all, into a folder that stays the one that was
        checked."""
        real = Path(os.path.realpath(os.path.join(self.cwd, path)))
        if not self._sees(str(real)):
            raise _absent(str(real))
        real.parent.mkdir(parents=True, exist_ok=True)
        folder = self._open(str(real.parent), os.O_RDONLY | os.O_DIRECTORY)
        made = f".prakta-{secrets.token_hex(8)}.tmp"
        try:
            try:
                mode = stat.S_IMODE(
                    os.stat(real.name, dir_fd=folder, follow_symlinks=False).st_mode
                )
            except FileNotFoundError:
                mode = None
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


def _path_of(fd: int) -> str:
    """Where an open file really is."""
    if get_path := getattr(fcntl, "F_GETPATH", None):  # macOS
        return os.fsdecode(fcntl.fcntl(fd, get_path, bytes(1024)).rstrip(b"\0"))
    return os.readlink(f"/proc/self/fd/{fd}")


def _absent(path: str) -> FileNotFoundError:
    return FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
