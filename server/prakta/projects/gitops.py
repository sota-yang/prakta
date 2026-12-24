"""Git operations on a project's machine, all through its :class:`MachineHandle`."""

from __future__ import annotations

import posixpath

from prakta.machines import MachineError, MachineHandle
from prakta_sdk import GitResult

from .errors import ProjectError

#: What only reads takes no lock on the index, since it runs beside the work of
#: others. ``diff`` does not heed this; see :func:`diff_text`.
ALWAYS = ("--no-optional-locks", "-c", "core.quotepath=off")
FALLBACK_IDENTITY = ["-c", "user.name=Prakta", "-c", "user.email=prakta@localhost"]


async def git(
    handle: MachineHandle, cwd: str, *args: str, check: bool = True, timeout: float | None = None
) -> GitResult:
    try:
        result = await handle.git([*ALWAYS, *args], cwd, timeout=timeout)
    except MachineError as exc:
        if exc.code == "not_found":
            raise ProjectError("not_found", f"{cwd} does not exist") from exc
        raise
    if check and result.code != 0:
        detail = (result.stderr or result.stdout).strip()
        command = next(
            arg for arg, before in zip(args, ("", *args), strict=False) if "-c" not in (arg, before)
        )
        raise ProjectError("git_failed", f"git {command} failed: {detail}")
    return result


async def out(handle: MachineHandle, cwd: str, *args: str) -> str:
    return (await git(handle, cwd, *args)).stdout.strip()


async def identity(handle: MachineHandle, cwd: str) -> list[str]:
    """``-c`` options giving commits an author when the machine has none configured."""
    found = await git(handle, cwd, "var", "GIT_COMMITTER_IDENT", check=False)
    return [] if found.code == 0 else FALLBACK_IDENTITY


async def current_branch(handle: MachineHandle, cwd: str) -> str:
    return (
        await git(handle, cwd, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    ).stdout.strip()


async def canonical_default_branch(handle: MachineHandle, cwd: str) -> str:
    """The repository's canonical default branch for a new project row.

    The stored default must not be whichever feature branch the owner happens
    to have checked out when the project is added (the main checkout may sit on
    a feature branch). Prefer the remote HEAD recorded locally by clones, then
    the conventional remote ``main``/``master`` ref, then the current branch.
    Kept offline: ``origin/HEAD`` is the same signal ``git clone`` writes, and
    the live main-checkout workspace follows the real checkout separately.
    The chosen name must resolve as a **local** branch because callers use it
    as a bare ref for ``merge-base``/``worktree add``; a remote-only name such
    as ``origin/main`` is not a valid start-point there in every git version.
    """
    candidate = ""
    head = await git(
        handle, cwd, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD", check=False
    )
    if head.code == 0:
        ref = head.stdout.strip()  # e.g. origin/main
        if "/" in ref:
            candidate = ref.split("/", 1)[1]
    if not candidate:
        for name in ("main", "master"):
            found = await git(
                handle,
                cwd,
                "rev-parse",
                "--verify",
                "-q",
                f"refs/remotes/origin/{name}",
                check=False,
            )
            if found.code == 0:
                candidate = name
                break
    if candidate:
        local = await git(
            handle, cwd, "rev-parse", "--verify", "-q", f"refs/heads/{candidate}", check=False
        )
        if local.code == 0:
            return candidate
    return await current_branch(handle, cwd) or "main"


#: Untracked tool caches that are no change of a branch and never block its
#: merge (a repo without a .gitignore still gets them from every test run).
CACHE_GLOBS = (
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".DS_Store",
)


def _cache_excludes() -> list[str]:
    excludes = [f":(exclude,glob)**/{name}/**" for name in CACHE_GLOBS[:-1]]
    return [*excludes, f":(exclude,glob)**/{CACHE_GLOBS[-1]}", ":(exclude,glob)**/*.pyc"]


async def dirty_files(handle: MachineHandle, cwd: str) -> list[str]:
    """Changed tracked files and untracked ones a commit would miss; tool
    caches excluded."""
    status = await git(
        handle,
        cwd,
        "status",
        "--porcelain",
        "-z",
        "--untracked-files=all",
        "--",
        ".",
        *_cache_excludes(),
    )
    return [entry[3:] for entry in status.stdout.split("\0") if len(entry) > 3]


async def stage_all(handle: MachineHandle, cwd: str) -> None:
    """Stage exactly what :func:`dirty_files` lists."""
    await git(handle, cwd, "add", "-A", "--", ".", *_cache_excludes())


async def last_commit(handle: MachineHandle, cwd: str) -> dict[str, str] | None:
    shown = await git(handle, cwd, "log", "-1", "--format=%H%x00%s%x00%cI", check=False)
    parts = shown.stdout.strip().split("\0")
    if shown.code != 0 or len(parts) != 3:
        return None
    return {"sha": parts[0], "subject": parts[1], "at": parts[2]}


async def checkout_of(handle: MachineHandle, cwd: str, branch: str) -> str:
    """The existing worktree (the main checkout included) that has ``branch``
    checked out, or ''."""
    listed = await out(handle, cwd, "worktree", "list", "--porcelain")
    path = ""
    for line in listed.splitlines():
        if line.startswith("worktree "):
            path = line.removeprefix("worktree ")
        elif line == f"branch refs/heads/{branch}" and await handle.exists(path):
            return path
    return ""


async def conflicted_files(handle: MachineHandle, cwd: str) -> list[str]:
    return [
        path
        for path in (await out(handle, cwd, "diff", "--name-only", "--diff-filter=U")).split("\n")
        if path
    ]


async def merge_base(handle: MachineHandle, cwd: str, base: str) -> str:
    found = await git(handle, cwd, "merge-base", base, "HEAD", check=False)
    return found.stdout.strip() if found.code == 0 else base


async def untracked(handle: MachineHandle, cwd: str) -> list[str]:
    """Untracked files a commit would take: tool caches excluded."""
    listed = await out(
        handle,
        cwd,
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        ".",
        *_cache_excludes(),
    )
    return [path for path in listed.split("\0") if path]


async def diff_text(handle: MachineHandle, cwd: str, base: str, *paths: str) -> str:
    """Working tree (committed + uncommitted, untracked included) against ``base``."""
    spec = ["--", *paths] if paths else []
    # Keeps the index unlocked. Only here, where a file merely touched has no
    # text to show: git would hand the setting on to the repository's hooks.
    unlocked = ("-c", "diff.autoRefreshIndex=false")
    tracked = await git(
        handle, cwd, *unlocked, "diff", "--no-color", "--no-ext-diff", "-M", base, *spec
    )
    parts = [tracked.stdout]
    for path in await untracked(handle, cwd):
        if paths and path not in paths:
            continue
        # --no-index exits 1 when the files differ, which they always do here.
        added = await git(
            handle, cwd, "diff", "--no-color", "--no-index", "--", "/dev/null", path, check=False
        )
        parts.append(added.stdout)
    return "".join(parts)


async def copy_worktree_include(handle: MachineHandle, main: str, worktree: str) -> list[str]:
    """Copy untracked files matching ``.worktreeinclude`` from the main checkout."""
    include = posixpath.join(main, ".worktreeinclude")
    if not await handle.exists(include):
        return []
    listed = await out(
        handle, main, "ls-files", "--others", "--ignored", f"--exclude-from={include}", "-z"
    )
    copied = [path for path in listed.split("\0") if path]
    for path in copied:
        await handle.copy_file(posixpath.join(main, path), posixpath.join(worktree, path))
    return copied


async def github_ready(handle: MachineHandle, main: str) -> bool:
    """A GitHub ``origin`` and a working ``gh`` on the machine."""
    remote = await git(handle, main, "config", "--get", "remote.origin.url", check=False)
    if "github.com" not in remote.stdout:
        return False
    try:
        return (await handle.run(["gh", "--version"], timeout=30)).code == 0
    except MachineError:
        return False
