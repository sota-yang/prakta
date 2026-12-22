"""Short captured commands: ``git.run``, ``command.run`` and ``git.find_repos``."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from pathlib import Path
from typing import Any

from prakta_machine.errors import OpError
from prakta_machine.paths import resolve

DEFAULT_TIMEOUT = 300.0
#: Directory names the repository scan never enters (besides hidden ones).
SCAN_SKIP = frozenset({"node_modules"})
# Heavy system/app/cache trees only pruned at the scan root (e.g. ~/Library on
# macOS), so a real project with one of these names deeper down is still found.
SCAN_SKIP_TOP = frozenset(
    {
        "Library",
        "Applications",
        "Caches",
        ".cache",
        "AppData",
        "Application Support",
        "Containers",
        "Group Containers",
        "node_modules",
    }
)
SCAN_LIMIT = 2000


async def run_command(
    argv: list[str],
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    workdir = str(resolve(cwd)) if cwd else None
    if workdir is not None and not os.path.isdir(workdir):
        raise OpError("not_found", f"cwd does not exist: {cwd}")
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=workdir,
            env={**os.environ, **(env or {})},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        raise OpError("spawn_failed", f"{argv[0]}: {exc.strerror or exc}") from exc
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout or DEFAULT_TIMEOUT)
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()
        raise
    return {
        "code": proc.returncode if proc.returncode is not None else -1,
        "stdout": stdout.decode(errors="replace"),
        "stderr": stderr.decode(errors="replace"),
    }


async def git(args: list[str], cwd: str, timeout: float | None = None) -> dict[str, Any]:
    try:
        return await run_command(
            ["git", *args],
            cwd,
            # Never block on a credential prompt nobody can answer.
            {"GIT_TERMINAL_PROMPT": "0"},
            timeout,
        )
    except TimeoutError as exc:
        raise OpError("git_error", f"git {' '.join(args[:2])} timed out") from exc


def find_repos(root: str, max_depth: int) -> dict[str, Any]:
    """Git working trees under ``root``; a repository is not searched further."""
    found: list[str] = []
    pending: list[tuple[Path, int]] = [(resolve(root), 0)]
    while pending and len(found) < SCAN_LIMIT:
        directory, depth = pending.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        if depth > 0 and any(entry.name == ".git" for entry in entries):
            found.append(str(directory))
            continue
        if depth >= max_depth:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.name in SCAN_SKIP:
                continue
            if depth == 0 and entry.name in SCAN_SKIP_TOP:
                continue
            with contextlib.suppress(OSError):
                if entry.is_dir(follow_symlinks=False):
                    pending.append((Path(entry.path), depth + 1))
    return {"repos": sorted(found)}
