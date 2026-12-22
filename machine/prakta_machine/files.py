"""File operations (``file.*`` methods)."""

from __future__ import annotations

import base64
import contextlib
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

from prakta_machine.errors import OpError
from prakta_machine.paths import resolve


def _io_error(exc: OSError, path: str) -> OpError:
    if isinstance(exc, FileNotFoundError):
        return OpError("not_found", f"no such file: {path}")
    return OpError("io_error", f"{path}: {exc.strerror or exc}")


def _entry(path: Path) -> dict[str, Any]:
    try:
        info = path.stat()
    except OSError:
        info = path.lstat()
    return {
        "name": path.name,
        "path": str(path),
        "is_dir": stat.S_ISDIR(info.st_mode),
        "size": info.st_size,
        "mtime": info.st_mtime,
    }


def _contained(target: Path, within: str | None) -> None:
    """With ``within``, ``target`` must really be under it: symlinks anywhere
    on the way are followed before the check."""
    if within is None:
        return
    root = os.path.realpath(resolve(within))
    real = os.path.realpath(target)
    if real != root and not real.startswith(root + os.sep):
        raise OpError("bad_request", f"{target} is outside {within}")


def read(path: str, encoding: str = "utf-8", within: str | None = None) -> dict[str, Any]:
    target = resolve(path)
    _contained(target, within)
    try:
        data = target.read_bytes()
    except OSError as exc:
        raise _io_error(exc, path) from exc
    if encoding == "base64":
        return {"data": base64.b64encode(data).decode(), "encoding": "base64"}
    try:
        return {"data": data.decode(), "encoding": "utf-8"}
    except UnicodeDecodeError as exc:
        raise OpError("io_error", f"{path} is not UTF-8 text") from exc


def write(
    path: str, data: str, encoding: str = "utf-8", within: str | None = None
) -> dict[str, Any]:
    """Atomic replace; parents are created and an existing file keeps its mode."""
    target = resolve(path)
    _contained(target, within)
    content = base64.b64decode(data) if encoding == "base64" else data.encode()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            with contextlib.suppress(FileNotFoundError):
                os.chmod(tmp, stat.S_IMODE(target.stat().st_mode))
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    except OSError as exc:
        raise _io_error(exc, path) from exc
    return {}


def list_dir(path: str) -> dict[str, Any]:
    target = resolve(path)
    try:
        children = sorted(target.iterdir(), key=lambda child: child.name)
    except OSError as exc:
        raise _io_error(exc, path) from exc
    return {"entries": [_entry(child) for child in children]}


def exists(path: str) -> dict[str, Any]:
    return {"exists": resolve(path).exists()}


def stat_path(path: str) -> dict[str, Any]:
    target = resolve(path)
    if not target.exists() and not target.is_symlink():
        return {"entry": None}
    return {"entry": _entry(target)}


def copy(src: str, dst: str) -> dict[str, Any]:
    """Copy one file (a symlink is copied as a link), creating parents."""
    source, target = resolve(src), resolve(dst)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    except OSError as exc:
        raise _io_error(exc, src) from exc
    return {}
