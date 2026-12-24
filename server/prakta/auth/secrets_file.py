"""The owner secrets file (Decision 12): plain JSON, mode 0600.

Layout::

    {"version": 1,
     "owner_token": "ptok_…",
     "digest_key": "<random>",
     "plugins": {"<plugin>": {"<key>": "<value>"}},
     "providers": {"<provider id>": "<api key>"}}

Nothing here logs or reprs a secret value.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("prakta.auth")

FILE_MODE = 0o600
DIR_MODE = 0o700
TOKEN_PREFIX = "ptok_"


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _stamp(info: os.stat_result) -> tuple[int, int, int]:
    return (info.st_mtime_ns, info.st_size, info.st_ino)


class SecretsFile:
    """Serialised read-modify-write access to the secrets file.

    Reads are cached and re-read when the file's mtime, size or inode changes, so an owner
    editing the file by hand is picked up without a restart.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = asyncio.Lock()
        self._cache: dict[str, Any] | None = None
        self._cache_stamp: tuple[int, int, int] | None = None

    def __repr__(self) -> str:
        return f"SecretsFile({str(self.path)!r})"

    async def ensure(self) -> str | None:
        """Create the file and the owner token when missing.

        Returns the token only when this call created it, so the caller can
        show it once.
        """
        async with self._lock:
            data = self._read()
            token = data.get("owner_token")
            if isinstance(token, str) and token:
                return None
            token = new_token()
            data["owner_token"] = token
            self._write(data)
            return token

    async def read(self) -> dict[str, Any]:
        async with self._lock:
            return self._read()

    async def update(self, change: Callable[[dict[str, Any]], None]) -> None:
        async with self._lock:
            data = self._read()
            change(data)
            self._write(data)

    def _read(self) -> dict[str, Any]:
        try:
            info = self.path.stat()
        except FileNotFoundError:
            self._cache, self._cache_stamp = None, None
            return {"version": 1}
        if stat.S_IMODE(info.st_mode) & 0o077:
            log.warning("secrets file %s was readable by others; resetting mode to 0600", self.path)
            os.chmod(self.path, FILE_MODE)
        if self._cache is not None and self._cache_stamp == _stamp(info):
            return json.loads(json.dumps(self._cache))
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            # The message names the position only; the content may hold secrets.
            raise ValueError(
                f"the secrets file {self.path} is not valid JSON (line {exc.lineno})"
            ) from None
        if not isinstance(data, dict):
            raise ValueError(f"the secrets file {self.path} must hold a JSON object")
        self._cache, self._cache_stamp = data, _stamp(info)
        return json.loads(json.dumps(data))

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
        data.setdefault("version", 1)
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
            raise
        info = self.path.stat()
        self._cache, self._cache_stamp = json.loads(json.dumps(data)), _stamp(info)
