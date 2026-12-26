"""Backups: a database dump, the data dir and the secrets file in one directory
per run, the newest few kept."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import tarfile
from collections.abc import Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import postgres
from .runner import Runner, open_private

DUMP = "database.dump"
DATA = "data.tar.gz"
SECRETS = "secrets.json"
MANIFEST = "manifest.json"
DEFAULT_KEEP = 7

_NAME = re.compile(r"^\d{8}T\d{6}Z(-[a-z-]+)?$")

log = logging.getLogger("prakta.ops")


def write_private(path: Path, text: str) -> None:
    """Write ``path`` atomically with mode 0600 (its directory 0700 when created)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any]) -> None:
    write_private(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def backups(root: Path) -> list[Path]:
    """Finished backups under ``root``, oldest first."""
    if not root.is_dir():
        return []
    found = [path for path in root.iterdir() if path.is_dir() and _NAME.match(path.name)]
    return sorted(found, key=lambda path: (path.name[:16], path.stat().st_mtime_ns))


def stale(root: Path, keep: int, protect: Collection[Path] = ()) -> list[Path]:
    """The backups to delete so the newest ``keep`` remain; ``protect`` (the
    dump a pending rollback needs) is never deleted."""
    found = backups(root)
    protected = {path.resolve() for path in protect}
    old = found[: max(len(found) - keep, 0)]
    return [path for path in old if path.resolve() not in protected]


def _tar(data_dir: Path, target: Path, skip: Path) -> None:
    skip = skip.resolve()

    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        source = data_dir.parent / info.name
        path = source.resolve()
        if path == skip or path.is_relative_to(skip):
            return None
        # Restore accepts only plain files and directories, so the archive
        # holds nothing else: a hard link becomes a copy of its file.
        if info.islnk():
            info.type, info.linkname, info.size = tarfile.REGTYPE, "", source.stat().st_size
        if not (info.isreg() or info.isdir()):
            log.warning("backup leaves out %s: links and special files are not restorable", source)
            return None
        return info

    with open_private(target) as out, tarfile.open(fileobj=out, mode="w:gz") as archive:
        if data_dir.exists():
            archive.add(data_dir, arcname=data_dir.name, filter=keep)


def _copy_private(source: Path, target: Path) -> None:
    if source.exists():
        write_private(target, source.read_text(encoding="utf-8"))


async def run(
    runner: Runner,
    *,
    root: Path,
    url: str,
    tools: postgres.Tools,
    data_dir: Path,
    secrets: Path,
    version: str,
    label: str = "",
    keep: int = DEFAULT_KEEP,
    protect: Collection[Path] = (),
    now: datetime | None = None,
) -> Path:
    """Make one backup under ``root`` and prune old ones; returns its directory.

    It is assembled in ``<name>.partial`` and renamed when complete, so an
    interrupted backup never counts as one.
    """
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    name = f"{stamp}-{label}" if label else stamp
    final = root / name
    partial = root / f"{name}.partial"
    manifest = {"created_at": stamp, "version": version, "database": postgres.database_name(url)}

    await runner.do(f"create {partial}", lambda: partial.mkdir(mode=0o700, parents=True))
    try:
        await postgres.dump(runner, tools, url, partial / DUMP)
        await runner.do(
            f"archive {data_dir} to {partial / DATA}",
            lambda: asyncio.to_thread(_tar, data_dir, partial / DATA, root),
        )
        await runner.do(
            f"copy {secrets} to {partial / SECRETS}",
            lambda: _copy_private(secrets, partial / SECRETS),
        )
        await runner.do(
            f"write {partial / MANIFEST}", lambda: write_json(partial / MANIFEST, manifest)
        )
        await runner.do(f"rename it to {final}", lambda: partial.rename(final))
    except BaseException:
        if not runner.dry_run:
            shutil.rmtree(partial, ignore_errors=True)
        raise
    for path in stale(root, keep, [*protect, final]):
        await runner.do(f"remove old backup {path}", lambda path=path: shutil.rmtree(path))
    return final
