# ruff: noqa: RUF001
"""The ``projects`` block: projects, branches/worktrees, diffs, merges."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import posixpath
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from prakta import Facade, config
from prakta.db import Database, notify
from prakta.live import Live
from prakta.machines import MachineError, MachineHandle, Machines

from . import github, gitops
from .errors import ProjectError
from .gitops import git, out
from .notes import read_notes, write_notes
from .shapes import (
    build_tree,
    change_stat,
    changed_lines,
    file_lines,
    language,
    parse_diff,
    parse_name_status,
)

#: Live topic: ``{"op": "upsert", "data": Project}`` after any project/branch change.
TOPIC = "projects"
CLONE_TIMEOUT = 1800.0
NETWORK_TIMEOUT = 300.0
MERGE_FLAGS = {"squash": "--squash", "merge": "--merge", "rebase": "--rebase"}
#: Stable route/name of the owner's checkout, independent of its live git branch.
BASE_WORKSPACE = "@base"
#: Prefix for non-resolvable historical workspace rows in the tree.
GONE_WORKSPACE_PREFIX = "@gone/"

#: Longest workspace title kept; a longer one is cut.
TITLE_CHARS = 120
#: Seconds a branch's pull request read from ``gh`` is reused by the status read.
PR_CACHE_SECONDS = 30.0
#: Most uncommitted paths a status read lists (the count is always exact).
STATUS_FILES = 50

_BRANCH_SELECT: LiteralString = """
    SELECT b.*, (
        SELECT pr.number FROM prakta.pull_requests pr
        WHERE pr.branch_id = b.id ORDER BY pr.created_at DESC LIMIT 1
    ) AS pr_number, t.title AS title
    FROM prakta.branches b
    LEFT JOIN prakta.workspace_titles t ON t.branch_id = b.id
"""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-.") or "project"


def short_id(machine_id: str, path: str) -> str:
    """Four hex digits telling same-name projects apart (worktree dirs, ids)."""
    return hashlib.sha1(f"{machine_id}:{path}".encode()).hexdigest()[:4]


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def _display(path: str, home: str | None) -> str:
    if home and (path == home or path.startswith(home + "/")):
        return "~" + path[len(home) :]
    return path


async def _canonical_paths(handle: MachineHandle, paths: list[str]) -> list[str]:
    """``paths`` with symlinks resolved on the machine, one per input; a path
    that cannot be resolved keeps its spelling."""
    if not paths:
        return []
    script = 'for p; do (cd "$p" 2>/dev/null && pwd -P) || echo; done'
    try:
        result = await handle.run(["sh", "-c", script, "sh", *paths])
    except Exception:  # noqa: BLE001 -- canonical spelling is a best-effort comparison aid
        return list(paths)
    lines = result.stdout.split("\n")
    return [(lines[i] if i < len(lines) else "") or path for i, path in enumerate(paths)]


def _repo_name(url: str) -> str:
    tail = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return tail.removesuffix(".git") or "project"


def _clean_title(title: str | None) -> str:
    line = " ".join((title or "").split())
    return line if len(line) <= TITLE_CHARS else line[: TITLE_CHARS - 1] + "…"


def _relative(path: str) -> str:
    cleaned = posixpath.normpath(path.lstrip("/"))
    if cleaned.startswith("..") or cleaned == ".":
        raise ProjectError("invalid", f"path escapes the worktree: {path}")
    return cleaned


log = logging.getLogger(__name__)


class Projects(Facade):
    """Project/branch/worktree lifecycle and repository facts.

    A project is a git checkout on one machine. Each branch is a worktree at
    ``~/.prakta/worktrees/<name>-<short id>/<branch>`` whose files listed by
    the repo's ``.worktreeinclude`` are copied from the main checkout. Every
    git and file operation runs through the machine's
    :class:`~prakta.machines.MachineHandle`, so remote machines behave like
    the main one; the local filesystem holds only a project's notes.

    Ids: a project id is its name slug, suffixed with the short id when the
    name is taken; a branch id is ``<project id>/<branch name>``. Refusals
    raise :class:`ProjectError`; an absent daemon raises
    :class:`~prakta.machines.MachineOffline`.
    """

    dependencies = (Database, Machines, Live)

    def __init__(
        self, db: Database, machines: Machines, live: Live, data_dir: Path | None = None
    ) -> None:
        self.db = db
        self.machines = machines
        self.live = live
        self.data_dir = data_dir or config.data_dir()
        #: Async callbacks ``(branch_id) -> None`` after a branch row is deleted.
        self._branch_deleted_listeners: list[Any] = []
        #: Async callbacks ``(project_id) -> None`` after a project is deleted.
        self._project_deleted_listeners: list[Any] = []
        #: Async callbacks ``(project_id, branch_id|None)`` before deletion.
        self._deletion_guards: list[Any] = []
        #: Branch id -> (monotonic read time, GitHub-ready, its pull request or None).
        self._reading_facts: dict[str, asyncio.Lock] = {}
        self._pr_cache: dict[str, tuple[float, bool, dict[str, Any] | None]] = {}

    def register_branch_deleted_listener(self, listener: Any) -> None:
        """Let owning blocks (workers) detach their rows when a branch goes."""
        self._branch_deleted_listeners.append(listener)

    def register_project_deleted_listener(self, listener: Any) -> None:
        """Let workers mark every run of a removed project's workspace gone."""
        self._project_deleted_listeners.append(listener)

    def register_deletion_guard(self, guard: Callable[[str, str | None], Awaitable[None]]) -> None:
        """Share the worker-busy check between project, branch and merge deletion."""
        self._deletion_guards.append(guard)

    # ------------------------------------------------------------ projects

    async def list_projects(self, *, machine_id: str | None = None) -> list[dict[str, Any]]:
        """Projects (``Project`` shape plus ``name``/``label``/``short_id``)."""
        machines = {m["id"]: m for m in await self.machines.list_machines()}
        async with self.db.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                "SELECT * FROM prakta.projects WHERE %(m)s::text IS NULL OR machine_id = %(m)s "
                "ORDER BY name, created_at",
                {"m": machine_id},
            )
            projects = await cur.fetchall()
            branches = await self._branch_rows(conn, [p["id"] for p in projects])
        return [self._project_json(p, projects, machines, branches) for p in projects]

    async def get_project(self, project_id: str) -> dict[str, Any]:
        """One project (``ProjectDetail`` shape) with its branches."""
        for project in await self.list_projects():
            if project["id"] == project_id:
                return {**project, "branches": await self.list_branches(project_id)}
        raise ProjectError("not_found", f"no project {project_id}")

    async def notes(self, project_id: str) -> str:
        """What Bots and Workers are told about the project (Markdown)."""
        await self._project(project_id)
        return await asyncio.to_thread(read_notes, self.data_dir, project_id)

    async def save_notes(self, project_id: str, text: str) -> str:
        """Replace the notes. Raises :class:`ValueError` for ones too long."""
        await self._project(project_id)
        await asyncio.to_thread(write_notes, self.data_dir, project_id, text)
        return await self.notes(project_id)

    async def create_project(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Add a project on a machine (default: the main machine).

        ``spec["mode"]`` (inferred when absent): ``path`` registers an
        existing checkout at ``path``; ``clone`` clones ``remote_url`` into
        the machine's new-projects dir (or ``path``); ``new`` creates an
        empty repository there with one empty commit. ``id``/``name`` names
        the project, ``check_command`` is stored as given.
        """
        machine_id = spec.get("machine_id") or await self._main_machine_id()
        handle = await self.machines.get(machine_id)
        mode = spec.get("mode") or (
            "clone" if spec.get("remote_url") else "path" if spec.get("path") else "new"
        )
        name = spec.get("name") or spec.get("id") or ""
        if mode == "path":
            path = handle.expand(spec.get("path") or "")
            found = await git(handle, path, "rev-parse", "--show-toplevel", check=False)
            if found.code != 0:
                raise ProjectError("invalid", f"{path} is not a git repository")
            path = found.stdout.strip()
        elif mode in ("clone", "new"):
            if mode == "clone":
                remote_url = str(spec.get("remote_url") or "")
                if not remote_url:
                    raise ProjectError("invalid", "clone needs a remote_url")
                name = name or _repo_name(remote_url)
            if not name:
                raise ProjectError("invalid", "a new project needs a name")
            path = handle.expand(spec.get("path") or f"{handle.info.projects_dir}/{name}")
            # The daemon resolves command cwds against its own cwd, so make a
            # caller-supplied relative path absolute against the machine home.
            if not posixpath.isabs(path):
                path = posixpath.join(handle.home, path)
            if await handle.exists(path):
                raise ProjectError("conflict", f"{path} already exists")
            if mode == "clone":
                await git(handle, handle.home, "clone", remote_url, path, timeout=CLONE_TIMEOUT)
            else:
                branch = spec.get("default_branch") or "main"
                await git(handle, handle.home, "init", "-q", "-b", branch, path)
                author = await gitops.identity(handle, path)
                await git(
                    handle, path, *author, "commit", "-q", "--allow-empty", "-m", "Initial commit"
                )
        else:
            raise ProjectError("invalid", f"unknown mode {mode}")

        name = name or posixpath.basename(path)
        default_branch = await gitops.canonical_default_branch(handle, path)
        remote = await git(handle, path, "config", "--get", "remote.origin.url", check=False)
        sid = short_id(machine_id, path)
        async with self.db.transaction() as conn:
            cur = await conn.execute(
                "SELECT id FROM prakta.projects WHERE machine_id = %s AND path = %s",
                (machine_id, path),
            )
            if (existing := await cur.fetchone()) is not None:
                raise ProjectError("conflict", f"{path} is already project {existing[0]}")
            project_id = _slug(name)
            cur = await conn.execute("SELECT 1 FROM prakta.projects WHERE id = %s", (project_id,))
            if await cur.fetchone() is not None:
                project_id = f"{project_id}-{sid}"
            await conn.execute(
                """
                INSERT INTO prakta.projects
                    (id, machine_id, name, path, remote_url, default_branch, check_command)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    project_id,
                    machine_id,
                    name,
                    path,
                    remote.stdout.strip(),
                    default_branch,
                    spec.get("check_command") or "",
                ),
            )
        return await self._published(project_id)

    async def scan_candidates(
        self, machine_id: str | None = None, *, root: str | None = None, max_depth: int = 4
    ) -> list[dict[str, Any]]:
        """First-run scan: git repos under the machine's home (hidden dirs and
        ``node_modules`` skipped) not yet added, as ``{path, name, parent,
        last_commit_at}`` (``None`` for a repository without commits)."""
        machine_id = machine_id or await self._main_machine_id()
        handle = await self.machines.get(machine_id)
        repos = await handle.find_repos(handle.expand(root or handle.home), max_depth)
        async with self.db.connection() as conn:
            cur = await conn.execute(
                "SELECT path FROM prakta.projects WHERE machine_id = %s", (machine_id,)
            )
            known = [row[0] for row in await cur.fetchall()]
        # A symlinked home makes the same checkout show up under two spellings.
        canonical = await _canonical_paths(handle, [*repos, *known])
        added = set(known) | set(canonical[len(repos) :])
        found = []
        for path, real in zip(repos, canonical[: len(repos)], strict=True):
            if path in added or real in added:
                continue
            last = await git(handle, path, "log", "-1", "--format=%cI", check=False)
            found.append(
                {
                    "path": path,
                    "name": posixpath.basename(path),
                    "parent": _display(posixpath.dirname(path), handle.home),
                    "last_commit_at": last.stdout.strip() or None,
                }
            )
        return found

    async def activate_quiet(self, project_id: str) -> dict[str, Any]:
        """Turn a quiet project active when work starts, cloning it if its path is missing."""
        project = await self._project(project_id)
        handle = await self.machines.get(project["machine_id"])
        if project["tier"] == "quiet":
            if not await handle.exists(project["path"]):
                if not project["remote_url"]:
                    raise ProjectError("invalid", f"{project['path']} is missing and has no remote")
                await git(
                    handle,
                    handle.home,
                    "clone",
                    project["remote_url"],
                    project["path"],
                    timeout=CLONE_TIMEOUT,
                )
            await self.db.execute(
                "UPDATE prakta.projects SET tier = 'active', updated_at = now() WHERE id = %s",
                (project_id,),
            )
        return await self._published(project_id)

    async def file_tree(self, project_id: str, ref: str = "HEAD") -> dict[str, Any]:
        """The main checkout's tree at ``ref`` (``FileTreeResponse``)."""
        project = await self._project(project_id)
        handle = await self.machines.get(project["machine_id"])
        listed = await out(handle, project["path"], "ls-tree", "-r", "--name-only", "-z", ref)
        return {
            "root": project["path"],
            "tree": build_tree([p for p in listed.split("\0") if p], {}),
        }

    async def read_file(self, project_id: str, path: str, ref: str = "HEAD") -> str:
        """One file of the main checkout at ``ref``."""
        project = await self._project(project_id)
        handle = await self.machines.get(project["machine_id"])
        shown = await git(handle, project["path"], "show", f"{ref}:{_relative(path)}", check=False)
        if shown.code != 0:
            raise ProjectError("not_found", f"{path} not found at {ref}")
        return shown.stdout

    # ------------------------------------------------------------ branches

    async def create_branch(
        self, project_id: str, name: str, *, base: str | None = None, title: str = ""
    ) -> dict[str, Any]:
        """Create branch ``name`` from ``base`` (default branch) in a new worktree.

        A branch git already has keeps its commits (``base`` only names what
        it merges into) and is never deleted by Prakta: it gets a new
        worktree, which merging or deleting removes, or keeps the linked
        worktree it is checked out in (it is then adopted: merging or
        deleting it leaves that worktree alone too). One checked
        out in the main checkout is refused (``conflict``); so is one Prakta
        already has. ``title`` is the workspace's first display name.
        """
        project = await self._project(project_id)
        handle = await self.machines.get(project["machine_id"])
        main = project["path"]
        if name == BASE_WORKSPACE or name.startswith(GONE_WORKSPACE_PREFIX):
            raise ProjectError("invalid", f"{name} is a reserved workspace identity")
        base_ref = await self._create_base_ref(project, base)
        checked = await git(handle, main, "check-ref-format", "--branch", name, check=False)
        if checked.code != 0 or name.startswith("-"):
            raise ProjectError("invalid", f"not a valid branch name: {name}")
        async with self.db.connection() as conn:
            cur = await conn.execute(
                "SELECT 1 FROM prakta.branches WHERE id = %s", (f"{project_id}/{name}",)
            )
            if await cur.fetchone() is not None:
                raise ProjectError("conflict", f"branch {name} already exists")
        worktree = posixpath.join(self._worktrees_root(project, handle), name)
        adopted = False
        # Whether this call itself created the git branch (vs adopting an
        # existing one); used to roll the branch back if include-copy fails.
        worktree_created_here = False
        known = await git(
            handle, main, "rev-parse", "--verify", "-q", f"refs/heads/{name}", check=False
        )
        existed = known.code == 0
        branch_created = not existed
        if existed:
            await git(handle, main, "worktree", "prune", check=False)
            checkout = await gitops.checkout_of(handle, main, name)
            if checkout == main:
                raise ProjectError(
                    "conflict",
                    f"branch {name} is checked out in the main checkout {main}; "
                    "switch that to another branch first",
                )
            if checkout:
                worktree, adopted = checkout, True
            else:
                await self._add_worktree(handle, main, worktree, name)
                worktree_created_here = True
            found = await git(handle, main, "merge-base", base_ref, name, check=False)
            base_sha = found.stdout.strip() or await out(handle, main, "rev-parse", base_ref)
            head_sha = known.stdout.strip()
        else:
            await self._add_worktree(handle, main, worktree, name, new_from=base_ref)
            worktree_created_here = True
            base_sha = head_sha = await out(handle, main, "rev-parse", base_ref)
        # Copy .worktreeinclude files. A failure must not leave a half-ready
        # worktree that a retry would silently adopt and skip the copy.
        try:
            await self._copy_include(handle, main, worktree)
        except ProjectError:
            if worktree_created_here:
                await self._rollback_new_worktree(
                    handle, main, worktree, name, branch_created=branch_created
                )
            raise
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO prakta.branches
                    (id, project_id, name, worktree_path, base_branch, base_sha, head_sha,
                     adopted, branch_existed)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    f"{project_id}/{name}",
                    project_id,
                    name,
                    worktree,
                    base_ref,
                    base_sha,
                    head_sha,
                    adopted,
                    existed,
                ),
            )
            if title := _clean_title(title):
                await conn.execute(
                    "INSERT INTO prakta.workspace_titles (branch_id, title) VALUES (%s, %s)",
                    (f"{project_id}/{name}", title),
                )
        await self._published(project_id)
        return await self.get_branch(f"{project_id}/{name}")

    async def _create_base_ref(self, project: dict[str, Any], base: str | None) -> str:
        """Resolve the reserved base identity to the branch live there."""
        if base in (BASE_WORKSPACE, f"{project['id']}/{BASE_WORKSPACE}"):
            return await self.live_checkout_branch(project)
        return base or str(project["default_branch"] or "main")

    @staticmethod
    async def _add_worktree(
        handle: MachineHandle, main: str, worktree: str, name: str, *, new_from: str = ""
    ) -> None:
        args = ["-b", name, worktree, new_from] if new_from else [worktree, name]
        added = await git(handle, main, "worktree", "add", "-q", *args, check=False)
        if added.code != 0:
            code = "conflict" if "already" in added.stderr else "git_failed"
            raise ProjectError(code, added.stderr.strip())

    async def _copy_include(self, handle: MachineHandle, main: str, worktree: str) -> list[str]:
        try:
            return await gitops.copy_worktree_include(handle, main, worktree)
        except Exception as exc:
            raise ProjectError(
                "include_failed",
                f"copied .worktreeinclude files into {worktree} failed: {exc}",
            ) from exc

    async def _rollback_new_worktree(
        self, handle: MachineHandle, main: str, worktree: str, name: str, *, branch_created: bool
    ) -> None:
        await git(handle, main, "worktree", "remove", "--force", worktree, check=False)
        await git(handle, main, "worktree", "prune", check=False)
        if branch_created:
            await git(handle, main, "branch", "-q", "-D", name, check=False)

    async def list_branches(self, project_id: str) -> list[dict[str, Any]]:
        """Branches (``Branch`` shape) with the facts last synced from git."""
        await self._project(project_id)
        async with self.db.connection() as conn:
            rows = await self._branch_rows(conn, [project_id])
        return [self._branch_json(row) for row in rows]

    async def get_branch(self, branch_id: str) -> dict[str, Any]:
        return self._branch_json(await self._branch(branch_id))

    async def rename_workspace(self, branch_id: str, title: str) -> dict[str, Any]:
        """Set a branch workspace's display name; an empty one clears it (the
        rail falls back to the first run's title). The git branch keeps its
        name; the synthetic base checkout cannot be renamed."""
        branch = await self._managed_row(branch_id, "改名")
        async with self.db.transaction() as conn:
            if cleaned := _clean_title(title):
                await conn.execute(
                    """
                    INSERT INTO prakta.workspace_titles (branch_id, title) VALUES (%s, %s)
                    ON CONFLICT (branch_id) DO UPDATE SET title = EXCLUDED.title,
                        updated_at = now()
                    """,
                    (branch["id"], cleaned),
                )
            else:
                await conn.execute(
                    "DELETE FROM prakta.workspace_titles WHERE branch_id = %s", (branch["id"],)
                )
        await self._published(branch["project_id"])
        return await self.get_branch(branch["id"])

    async def branch_view(self, branch_id: str) -> dict[str, Any]:
        """``Branch`` JSON for a ref, including the synthetic default-branch
        base checkout (a session-scoped resolver that must not 404 there)."""
        try:
            return await self.get_branch(branch_id)
        except ProjectError:
            return self._branch_json(await self._base_branch(branch_id))

    async def touch_branch(self, branch_id: str, *, live: bool) -> dict[str, Any]:
        """Mark a branch live (a worker runs in it) or idle; records activity."""
        branch = await self._branch(branch_id)
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.branches SET listed_as = %s, last_active_at = now(), "
                "updated_at = now() WHERE id = %s",
                ("live" if live else "idle", branch_id),
            )
            await conn.execute(
                "UPDATE prakta.projects SET last_active_at = now() WHERE id = %s",
                (branch["project_id"],),
            )
        await self._published(branch["project_id"])
        return await self.get_branch(branch_id)

    async def diff(self, branch_id: str, *, base: str | None = None) -> dict[str, Any]:
        """``Diff`` of the worktree (commits, uncommitted and untracked) against
        its merge base with ``base`` (default: the branch's base)."""
        branch, _, handle = await self._context(branch_id, allow_base=True)
        worktree = branch["worktree_path"]
        base_ref = base or branch["base_branch"]
        merge_base = await gitops.merge_base(handle, worktree, base_ref)
        files = parse_diff(await gitops.diff_text(handle, worktree, merge_base))
        return {
            "base": base_ref,
            "head": branch["name"],
            "base_sha": merge_base,
            "added": sum(f["added"] for f in files),
            "removed": sum(f["removed"] for f in files),
            "files": files,
        }

    async def branch_files(self, branch_id: str) -> dict[str, Any]:
        """The worktree's tree marked with changes against the base (``FileTreeResponse``)."""
        branch, _, handle = await self._context(branch_id, allow_base=True)
        worktree = branch["worktree_path"]
        merge_base = await gitops.merge_base(handle, worktree, branch["base_branch"])
        listed = await out(
            handle, worktree, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
        )
        statuses = parse_name_status(
            await out(handle, worktree, "diff", "--name-status", "-z", "-M", merge_base)
        )
        for path in await gitops.untracked(handle, worktree):
            statuses[path] = "added"
        paths = {p for p in listed.split("\0") if p} | set(statuses)
        return {"root": worktree, "tree": build_tree(sorted(paths), statuses)}

    async def branch_file(self, branch_id: str, path: str) -> dict[str, Any]:
        """One worktree file with its changed lines (``FileContent``)."""
        branch, _, handle = await self._context(branch_id, allow_base=True)
        worktree = branch["worktree_path"]
        relative = _relative(path)
        try:
            content = await handle.read_file(posixpath.join(worktree, relative), within=worktree)
        except MachineError as exc:
            if exc.code == "not_found":
                raise ProjectError("not_found", f"no file {relative}") from exc
            if exc.code == "bad_request":
                raise ProjectError("invalid", f"{relative} leads outside the worktree") from exc
            raise ProjectError("invalid", f"{relative} is not a text file") from exc
        merge_base = await gitops.merge_base(handle, worktree, branch["base_branch"])
        changed = changed_lines(
            parse_diff(await gitops.diff_text(handle, worktree, merge_base, relative))
        )
        return {
            "path": relative,
            "content": content,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "language": language(relative),
            "lines": file_lines(content, set(changed)),
            "changed_lines": changed,
        }

    async def write_branch_file(
        self,
        branch_id: str,
        path: str,
        content: str,
        base_sha: str | None = None,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        """Save a file in the worktree; returns it as ``FileContent``.

        With ``base_sha`` the write is an optimistic compare-and-set: a file
        changed on disk since the reader loaded it (another session/agent)
        refuses with ``conflict`` and the current sha in details. ``force``
        bypasses the check (the UI's explicit overwrite).
        """
        branch, _, handle = await self._context(branch_id, allow_base=True)
        worktree = branch["worktree_path"]
        relative = _relative(path)
        target = posixpath.join(worktree, relative)
        if base_sha and not force:
            try:
                current = await handle.read_file(target, within=worktree)
            except MachineError as exc:
                if exc.code == "not_found":
                    current = ""
                elif exc.code == "bad_request":
                    raise ProjectError("invalid", f"{relative} leads outside the worktree") from exc
                else:
                    raise
            current_sha = hashlib.sha256(current.encode("utf-8")).hexdigest()
            if current_sha != base_sha:
                raise ProjectError(
                    "conflict",
                    f"{relative} changed on disk since it was opened",
                    {"path": relative, "sha": current_sha},
                )
        try:
            await handle.write_file(target, content, within=worktree)
        except MachineError as exc:
            if exc.code == "bad_request":
                raise ProjectError("invalid", f"{relative} leads outside the worktree") from exc
            raise
        return await self.branch_file(branch_id, path)

    async def sync_branch_facts(self, branch_id: str) -> dict[str, Any]:
        """Refresh head sha, dirty, ahead/behind and change counts from git.
        One at a time for a branch: an older reading must not land last."""
        async with self._reading_facts.setdefault(branch_id, asyncio.Lock()):
            return await self._sync_branch_facts(branch_id)

    async def _sync_branch_facts(self, branch_id: str) -> dict[str, Any]:
        branch, _, handle = await self._context(branch_id)
        worktree = branch["worktree_path"]
        head = await out(handle, worktree, "rev-parse", "HEAD")
        dirty = bool(await gitops.dirty_files(handle, worktree))
        counts = await out(
            handle,
            worktree,
            "rev-list",
            "--left-right",
            "--count",
            f"{branch['base_branch']}...HEAD",
        )
        behind, ahead = (int(n) for n in counts.split())
        diff = await self.diff(branch_id)
        await self.db.execute(
            """
            UPDATE prakta.branches SET head_sha = %s, dirty = %s, ahead = %s, behind = %s,
                added = %s, removed = %s, updated_at = now()
            WHERE id = %s
            """,
            (head, dirty, ahead, behind, diff["added"], diff["removed"], branch_id),
        )
        await self._published(branch["project_id"])
        return await self.get_branch(branch_id)

    async def merge_branch(
        self, branch_id: str, *, method: str = "squash", base: str | None = None
    ) -> dict[str, Any]:
        """Merge a branch into its base, then delete its worktree and branch
        (an adopted one's are left alone; Prakta only forgets it).

        Refused (``dirty``, details ``{"branch": [...]}``) while the worktree
        has uncommitted changes. A project with a GitHub ``origin`` on a
        machine with ``gh`` merges through a pull request: the open one
        :meth:`open_pull_request` recorded, else one created on the spot.
        GitHub refusing the merge (branch protection, required checks)
        raises ``merge_refused`` and leaves everything in place. Otherwise
        the merge commit is made outside the owner's
        checkout (a scratch worktree; ``rebase`` rebases the branch's own
        worktree) and the base branch moves to it. A checkout that has the
        base checked out is fast-forwarded with it; a local merge is refused
        (``dirty``, ``{"main": [...]}`` for the main checkout, ``{"base":
        [...]}`` for another worktree) while that checkout has uncommitted
        changes, a pull request merge leaves such a checkout alone. On
        conflict nothing changes and the result is ``{"merged": False,
        "conflicts": [...]}``; the branch stays.
        """
        if method not in MERGE_FLAGS:
            raise ProjectError("invalid", f"unknown merge method {method}")
        branch, project, handle = await self._managed_context(branch_id)
        await self._ensure_not_busy(project["id"], branch["id"])
        main, worktree, name = project["path"], branch["worktree_path"], branch["name"]
        target = await self._create_base_ref(project, base or branch["base_branch"])
        dirty = await gitops.dirty_files(handle, worktree)
        if dirty:
            raise ProjectError(
                "dirty",
                f"分支 {name} 里有没提交的改动，先提交或丢掉再合",
                {"branch": dirty},
            )
        snapshot = self._branch_json(branch)
        pr_number: int | None = None
        if await gitops.github_ready(handle, main):
            via = "github"
            pr_number = await self._open_pr_number(branch["id"])
            self._pr_cache.pop(branch["id"], None)
            conflicts, commit = await self._merge_github(
                handle,
                main,
                worktree,
                name,
                target,
                method,
                keep=bool(branch["branch_existed"]),
                pr=pr_number,
            )
        else:
            via = "local"
            conflicts, commit = await self._merge_local(
                handle, project, worktree, name, target, method
            )
        if conflicts:
            return {
                "merged": False,
                "conflicts": conflicts,
                "branch": snapshot,
                "base": target,
                "via": via,
                "pr_number": pr_number,
            }
        await self._remove_branch(handle, branch, project)
        return {
            "merged": True,
            "commit": commit,
            "branch": snapshot,
            "base": target,
            "via": via,
            "pr_number": pr_number,
        }

    async def delete_branch(self, branch_id: str) -> None:
        """Delete a branch and its worktree, merged or not (uncommitted work is
        lost); an adopted branch is only forgotten, its worktree and branch stay."""
        branch, project, handle = await self._managed_context(branch_id)
        await self._ensure_not_busy(project["id"], branch["id"])
        await self._remove_branch(handle, branch, project)

    async def commit_branch(self, branch_id: str, message: str) -> dict[str, Any]:
        """Stage every change in the worktree (tool caches excluded) and commit
        it with ``message``. Refused while a run is live there (``busy``) and
        when there is nothing to commit (``clean``)."""
        message = message.strip()
        if not message:
            raise ProjectError("invalid", "提交说明不能为空")
        branch, project, handle = await self._managed_context(branch_id, "提交")
        await self._ensure_not_busy(project["id"], branch["id"])
        worktree = branch["worktree_path"]
        files = await gitops.dirty_files(handle, worktree)
        if not files:
            raise ProjectError("clean", f"{branch['name']} 没有要提交的改动")
        await gitops.stage_all(handle, worktree)
        author = await gitops.identity(handle, worktree)
        await git(handle, worktree, *author, "commit", "-q", "-m", message)
        head = await gitops.last_commit(handle, worktree)
        return {
            "commit": head["sha"] if head else "",
            "subject": head["subject"] if head else message.splitlines()[0],
            "files": len(files),
            "branch": await self.sync_branch_facts(branch["id"]),
        }

    async def open_pull_request(
        self, branch_id: str, *, title: str | None = None
    ) -> dict[str, Any]:
        """Push the branch and open its GitHub pull request into its base,
        titled ``title`` (default: the workspace title), and record it; an
        open one for the branch is returned as is. Needs a GitHub ``origin``
        and ``gh`` (``invalid``); refused with uncommitted changes (``dirty``)
        or no commits ahead of the base (``clean``)."""
        branch, project, handle = await self._managed_context(branch_id, "开 PR")
        worktree, name = branch["worktree_path"], branch["name"]
        if not await gitops.github_ready(handle, project["path"]):
            raise ProjectError(
                "invalid",
                "这个项目没接 GitHub（origin 不在 github.com 或机器上没有 gh），开不了 PR",
            )
        dirty = await gitops.dirty_files(handle, worktree)
        if dirty:
            raise ProjectError(
                "dirty", f"分支 {name} 里有没提交的改动，先提交再开 PR", {"branch": dirty}
            )
        self._pr_cache.pop(branch["id"], None)
        existing = await github.view(handle, worktree, name)
        if existing is not None and existing["state"] in ("open", "draft"):
            await self._record_pr(branch, existing)
            return existing
        base = branch["base_branch"]
        ahead = await out(handle, worktree, "rev-list", "--count", f"{base}..HEAD")
        if ahead == "0":
            raise ProjectError("clean", f"{name} 相对 {base} 还没有提交，没有可开 PR 的内容")
        await git(handle, worktree, "push", "-q", "-u", "origin", name, timeout=NETWORK_TIMEOUT)
        subjects = await out(handle, worktree, "log", "--format=* %s", f"{base}..HEAD")
        head = await gitops.last_commit(handle, worktree)
        pr_title = (
            _clean_title(title) or branch.get("title") or (head["subject"] if head else "") or name
        )
        created = await github.gh(
            handle,
            worktree,
            "pr",
            "create",
            "--head",
            name,
            "--base",
            base,
            "--title",
            pr_title,
            "--body",
            subjects,
            timeout=120,
        )
        if created.code != 0:
            raise ProjectError("git_failed", f"gh pr create failed: {created.stderr.strip()}")
        number = github.number_from_url(created.stdout)
        pr = await github.view(handle, worktree, str(number or name))
        if pr is None:
            if number is None:
                raise ProjectError("git_failed", f"gh pr create printed no PR: {created.stdout}")
            pr = github.pr_json(
                {"number": number, "url": created.stdout.strip(), "title": pr_title}
            )
        await self._record_pr(branch, pr)
        return pr

    async def branch_status(self, branch_id: str) -> dict[str, Any]:
        """``WorkspaceStatus``: commits ahead/behind the base, uncommitted
        files, the last commit, whether a run is live there, and the open pull
        request (read through ``gh``, reused for ``PR_CACHE_SECONDS``)."""
        branch, project, handle = await self._context(branch_id, allow_base=True)
        worktree = branch["worktree_path"]
        base_checkout = bool(branch.get("main_checkout"))
        dirty = await gitops.dirty_files(handle, worktree)
        ahead = behind = None
        if not base_checkout:
            counts = await git(
                handle,
                worktree,
                "rev-list",
                "--left-right",
                "--count",
                f"{branch['base_branch']}...HEAD",
                check=False,
            )
            if counts.code == 0:
                behind, ahead = (int(n) for n in counts.stdout.split())
        busy_session = None
        if not base_checkout:
            try:
                await self._ensure_not_busy(project["id"], branch["id"])
            except ProjectError as exc:
                if exc.code != "busy":
                    raise
                busy_session = exc.details.get("session_id")
        github_ready, pr = (
            (False, None) if base_checkout else await self._branch_pr(branch, project, handle)
        )
        return {
            "id": branch["id"],
            "name": branch["name"],
            "title": branch.get("title") or None,
            "main_checkout": base_checkout,
            "path": worktree,
            "base": branch["base_branch"],
            "ahead": ahead,
            "behind": behind,
            "dirty_count": len(dirty),
            "dirty_files": dirty[:STATUS_FILES],
            "last_commit": await gitops.last_commit(handle, worktree),
            "busy": busy_session is not None,
            "busy_session_id": busy_session,
            "github": github_ready,
            "pr": pr,
        }

    async def _branch_pr(
        self, branch: dict[str, Any], project: dict[str, Any], handle: MachineHandle
    ) -> tuple[bool, dict[str, Any] | None]:
        """Whether the project can use GitHub, and the branch's pull request."""
        cached = self._pr_cache.get(branch["id"])
        if cached is not None and time.monotonic() - cached[0] < PR_CACHE_SECONDS:
            return cached[1], cached[2]
        pr = None
        ready = await gitops.github_ready(handle, project["path"])
        if ready:
            known = await self._open_pr_number(branch["id"])
            pr = await github.view(handle, branch["worktree_path"], str(known or branch["name"]))
            # Looked up by name, a finished PR may be an earlier same-name workspace's.
            if pr is not None and known is None and pr["state"] not in ("open", "draft"):
                pr = None
            if pr is not None:
                await self._record_pr(branch, pr)
        self._pr_cache[branch["id"]] = (time.monotonic(), ready, pr)
        return ready, pr

    async def _open_pr_number(self, branch_id: str) -> int | None:
        async with self.db.connection() as conn:
            cur = await conn.execute(
                "SELECT number FROM prakta.pull_requests WHERE branch_id = %s "
                "AND state IN ('open', 'draft') ORDER BY created_at DESC LIMIT 1",
                (branch_id,),
            )
            row = await cur.fetchone()
        return int(row[0]) if row else None

    async def _record_pr(self, branch: dict[str, Any], pr: dict[str, Any]) -> None:
        checks = pr["checks"] if pr["checks"] in ("running", "passed", "failed") else "unknown"
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO prakta.pull_requests
                    (id, branch_id, project_id, number, url, title, state, checks_state)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (project_id, number) DO UPDATE SET branch_id = EXCLUDED.branch_id,
                    url = EXCLUDED.url, title = EXCLUDED.title, state = EXCLUDED.state,
                    checks_state = EXCLUDED.checks_state
                """,
                (
                    f"{branch['project_id']}#{pr['number']}",
                    branch["id"],
                    branch["project_id"],
                    pr["number"],
                    pr["url"],
                    pr["title"],
                    pr["state"],
                    checks,
                ),
            )
        self._pr_cache[branch["id"]] = (time.monotonic(), True, pr)
        if branch.get("pr_number") != pr["number"]:
            await self._published(branch["project_id"])

    async def delete_project(self, project_id: str) -> None:
        """Forget a project and remove Prakta-managed worktrees. The owner's
        checkout and adopted worktrees are left on disk."""
        project = await self._project(project_id)
        await self._ensure_not_busy(project_id)
        async with self.db.connection() as conn:
            branches = await self._branch_rows(conn, [project_id])
        handle = await self.machines.get(project["machine_id"])
        for branch in branches:
            await self._remove_branch(handle, branch, project)
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.projects WHERE id = %s", (project_id,))
            await notify(conn, TOPIC, {"op": "delete", "data": {"id": project_id}})
        for listener in list(self._project_deleted_listeners):
            try:
                await listener(project_id)
            except Exception:
                name = getattr(listener, "__name__", str(listener))
                log.exception("projects: project-deleted listener %s failed", name)

    async def _ensure_not_busy(self, project_id: str, branch_id: str | None = None) -> None:
        for guard in list(self._deletion_guards):
            await guard(project_id, branch_id)

    # ------------------------------------------------------------ internals

    async def _merge_local(
        self,
        handle: MachineHandle,
        project: dict[str, Any],
        worktree: str,
        name: str,
        base: str,
        method: str,
    ) -> tuple[list[str], str]:
        """Conflicts, or the new head of ``base`` once it moved there."""
        main = project["path"]
        ref = f"refs/heads/{base}"
        found = await git(handle, main, "rev-parse", "--verify", "-q", ref, check=False)
        if found.code != 0:
            raise ProjectError("invalid", f"本地没有 {base} 分支，合不进去")
        old = found.stdout.strip()
        checkout = await gitops.checkout_of(handle, main, base)
        if checkout:
            dirty = await gitops.dirty_files(handle, checkout)
            if dirty:
                side = "main" if checkout == main else "base"
                raise ProjectError(
                    "dirty",
                    f"{checkout} 停在 {base} 上，还有没提交的改动；先提交或收起来再合",
                    {side: dirty},
                )
        if method == "rebase":
            author = await gitops.identity(handle, worktree)
            rebased = await git(handle, worktree, *author, "rebase", "-q", old, check=False)
            if rebased.code != 0:
                conflicts = await gitops.conflicted_files(handle, worktree)
                await git(handle, worktree, "rebase", "--abort", check=False)
                return conflicts or [rebased.stderr.strip()], ""
            new = await out(handle, worktree, "rev-parse", "HEAD")
        else:
            conflicts, new = await self._merge_commit(handle, project, name, base, old, method)
            if conflicts:
                return conflicts, ""
        if new != old:
            if checkout:
                await git(handle, checkout, "merge", "-q", "--ff-only", new)
            else:
                await git(handle, main, "update-ref", "-m", f"merge {name}", ref, new, old)
        return [], new

    async def _merge_commit(
        self,
        handle: MachineHandle,
        project: dict[str, Any],
        name: str,
        base: str,
        old: str,
        method: str,
    ) -> tuple[list[str], str]:
        """Merge (or squash) ``name`` onto commit ``old`` in a scratch worktree."""
        main = project["path"]
        # Branch names never start with a dot, so this cannot be a branch's worktree.
        scratch = posixpath.join(
            self._worktrees_root(project, handle), f".merge-{uuid.uuid4().hex[:8]}"
        )
        await git(handle, main, "worktree", "add", "-q", "--detach", scratch, old)
        try:
            author = await gitops.identity(handle, scratch)
            if method == "merge":
                into = "" if base in ("main", "master") else f" into {base}"
                merged = await git(
                    handle,
                    scratch,
                    *author,
                    "merge",
                    "-q",
                    "--no-ff",
                    "-m",
                    f"Merge branch '{name}'{into}",
                    name,
                    check=False,
                )
            else:
                merged = await git(handle, scratch, "merge", "-q", "--squash", name, check=False)
            if merged.code != 0:
                conflicts = await gitops.conflicted_files(handle, scratch)
                return conflicts or [merged.stderr.strip()], ""
            if method == "squash":
                staged = await git(handle, scratch, "diff", "--cached", "--quiet", check=False)
                if staged.code != 0:
                    subjects = await out(handle, scratch, "log", "--format=* %s", f"{old}..{name}")
                    message = f"Merge branch '{name}' (squash)\n\n{subjects}".rstrip()
                    await git(handle, scratch, *author, "commit", "-q", "-m", message)
            return [], await out(handle, scratch, "rev-parse", "HEAD")
        finally:
            removed = await git(handle, main, "worktree", "remove", "--force", scratch, check=False)
            if removed.code != 0:
                await handle.run(["rm", "-rf", scratch], timeout=60)
                await git(handle, main, "worktree", "prune", check=False)

    async def _merge_github(
        self,
        handle: MachineHandle,
        main: str,
        worktree: str,
        name: str,
        base: str,
        method: str,
        *,
        keep: bool = False,
        pr: int | None = None,
    ) -> tuple[list[str], str]:
        """Conflicts, or the merged head of ``origin/<base>``; the remote
        branch is deleted afterwards unless ``keep``. ``pr`` is the recorded
        open pull request to merge; without one the branch's is found or made."""
        await git(handle, worktree, "push", "-q", "-u", "origin", name, timeout=NETWORK_TIMEOUT)
        await git(handle, worktree, "fetch", "-q", "origin", base, timeout=NETWORK_TIMEOUT)
        author = await gitops.identity(handle, worktree)
        trial = await git(
            handle,
            worktree,
            *author,
            "merge",
            "--no-commit",
            "--no-ff",
            f"origin/{base}",
            check=False,
        )
        conflicts = await gitops.conflicted_files(handle, worktree) if trial.code != 0 else []
        await git(handle, worktree, "merge", "--abort", check=False)
        if conflicts:
            return conflicts, ""
        if pr is None:
            found = await github.view(handle, worktree, name)
            # By name, gh may return an earlier same-name workspace's finished PR.
            if found is None or found["state"] not in ("open", "draft"):
                created = await handle.run(
                    ["gh", "pr", "create", "--head", name, "--base", base, "--fill"],
                    cwd=worktree,
                    timeout=120,
                )
                if created.code != 0:
                    raise ProjectError(
                        "git_failed", f"gh pr create failed: {created.stderr.strip()}"
                    )
        merged = await handle.run(
            ["gh", "pr", "merge", str(pr or name), MERGE_FLAGS[method]],
            cwd=worktree,
            timeout=NETWORK_TIMEOUT,
        )
        if merged.code != 0:
            # Branch protection and required checks land here; nothing moved.
            raise ProjectError(
                "merge_refused",
                f"GitHub 没让合：{(merged.stderr or merged.stdout).strip()}",
                {"pr_number": pr} if pr else None,
            )
        await git(handle, worktree, "fetch", "-q", "origin", base, timeout=NETWORK_TIMEOUT)
        merged_head = await out(handle, worktree, "rev-parse", f"origin/{base}")
        # The local base follows only where that cannot fail: a clean checkout
        # of it fast-forwards, an unchecked-out branch moves if it is behind.
        checkout = await gitops.checkout_of(handle, main, base)
        if not checkout:
            await git(
                handle,
                worktree,
                "fetch",
                "-q",
                "origin",
                f"{base}:{base}",
                check=False,
                timeout=NETWORK_TIMEOUT,
            )
        elif not await gitops.dirty_files(handle, checkout):
            await git(handle, checkout, "merge", "-q", "--ff-only", merged_head, check=False)
        if not keep:
            await git(
                handle,
                worktree,
                "push",
                "-q",
                "origin",
                "--delete",
                name,
                check=False,
                timeout=NETWORK_TIMEOUT,
            )
        return [], merged_head

    async def _remove_branch(
        self, handle: MachineHandle, branch: dict[str, Any], project: dict[str, Any]
    ) -> None:
        main = project["path"]
        # An adopted branch is the owner's own worktree and branch: only the row goes.
        if not branch["adopted"]:
            if await handle.exists(branch["worktree_path"]):
                await git(handle, main, "worktree", "remove", "--force", branch["worktree_path"])
            else:
                await git(handle, main, "worktree", "prune")
            if not branch["branch_existed"]:
                removed = await git(handle, main, "branch", "-q", "-D", branch["name"], check=False)
                if removed.code != 0:
                    # Keep the branch row so the orphan git branch stays visible
                    # and the owner can retry rather than losing the record.
                    raise ProjectError(
                        "branch_delete_failed",
                        f"merged, but deleting git branch {branch['name']} failed: "
                        f"{removed.stderr.strip()}",
                    )
        await self.db.execute("DELETE FROM prakta.branches WHERE id = %s", (branch["id"],))
        await self._published(project["id"])
        for listener in list(self._branch_deleted_listeners):
            try:
                await listener(branch["id"])
            except Exception:
                name = getattr(listener, "__name__", str(listener))
                log.exception("projects: branch-deleted listener %s failed", name)

    async def _context(
        self, branch_id: str, *, allow_base: bool = False
    ) -> tuple[dict[str, Any], dict[str, Any], MachineHandle]:
        try:
            branch = await self._branch(branch_id)
        except ProjectError:
            if not allow_base:
                raise
            branch = await self._base_branch(branch_id)
        project = await self._project(branch["project_id"])
        return branch, project, await self.machines.get(project["machine_id"])

    async def live_checkout_branch(self, project: dict[str, Any]) -> str:
        """Branch currently checked out in the owner's own checkout
        (``project.path``). The synthetic base workspace is that directory, so
        its name follows the real checkout instead of the recorded canonical
        default going stale when the owner switches branches there. Falls back
        to the recorded default when the machine/git probe is unavailable."""
        path = project.get("path")
        if not path:
            return str(project.get("default_branch") or "main")
        try:
            handle = await self.machines.get(project["machine_id"])
            branch = await gitops.current_branch(handle, path)
        except Exception as exc:  # noqa: BLE001 -- read rail survives a missing machine
            log.debug("live checkout branch probe failed for %s: %s", project.get("id"), exc)
            branch = ""
        return branch or str(project.get("default_branch") or "main")

    async def main_checkout_row(self, project: dict[str, Any]) -> dict[str, Any]:
        """Tree row for the owner's own checkout, keyed by stable ``@base``."""
        live = await self.live_checkout_branch(project)
        return {
            "id": f"{project['id']}/{BASE_WORKSPACE}",
            "name": BASE_WORKSPACE,
            "live_branch": live,
            "base": live,
            "worktree_path": project["path"],
            "main_checkout": True,
        }

    async def _base_branch(self, branch_id: str) -> dict[str, Any]:
        """Synthetic branch row for the owner's own checkout.

        ``@base`` is the stable identity. The recorded default and the branch
        currently checked out are legacy aliases while no real branch row owns
        the requested name; an arbitrary stale live branch is not accepted.
        """
        project_id, sep, requested = branch_id.partition("/")
        if not sep or not project_id or not requested:
            raise ProjectError("not_found", f"no branch {branch_id}")
        project = await self._project(project_id)
        live = await self.live_checkout_branch(project)
        if requested not in (BASE_WORKSPACE, live, project["default_branch"]):
            raise ProjectError("not_found", f"no branch {branch_id}")
        return {
            "id": f"{project_id}/{BASE_WORKSPACE}",
            "project_id": project_id,
            "name": BASE_WORKSPACE,
            "live_branch": live,
            "worktree_path": project["path"],
            "base_branch": live,
            "base_sha": "",
            "head_sha": "",
            "dirty": False,
            "added": 0,
            "removed": 0,
            "ahead": 0,
            "behind": 0,
            "pr_number": None,
            "listed_as": "idle",
            "last_active_at": None,
            "main_checkout": True,
        }

    async def resolve_workspace(self, branch_id: str) -> dict[str, Any]:
        """The directory a stable workspace ref opens: a Prakta worktree or
        the owner's main checkout for ``@base`` / its legacy default alias."""
        try:
            branch = await self._branch(branch_id)
            return {
                "id": branch["id"],
                "project_id": branch["project_id"],
                "name": branch["name"],
                "cwd": branch["worktree_path"],
                "main_checkout": False,
            }
        except ProjectError:
            branch = await self._base_branch(branch_id)
            return {
                "id": branch["id"],
                "project_id": branch["project_id"],
                "name": BASE_WORKSPACE,
                "live_branch": branch["live_branch"],
                "cwd": branch["worktree_path"],
                "main_checkout": True,
            }

    async def _managed_context(
        self, branch_id: str, action: str = "合并或删除"
    ) -> tuple[dict[str, Any], dict[str, Any], MachineHandle]:
        """Context for merge/delete/commit/PR: a real branch row only. The
        synthetic base checkout must never be changed through Prakta."""
        try:
            return await self._context(branch_id)
        except ProjectError as exc:
            await self._refuse_base(branch_id, exc, action)
            raise

    async def _managed_row(self, branch_id: str, action: str) -> dict[str, Any]:
        """A real branch row without reaching its machine (title edits)."""
        try:
            return await self._branch(branch_id)
        except ProjectError as exc:
            await self._refuse_base(branch_id, exc, action)
            raise

    async def _refuse_base(self, branch_id: str, exc: ProjectError, action: str) -> None:
        """Turn a missing row that names the base checkout into a refusal."""
        if exc.code != "not_found":
            return
        try:
            base = await self._base_branch(branch_id)
        except ProjectError as base_exc:
            raise base_exc from exc
        raise ProjectError(
            "invalid",
            f"{base['live_branch']} 是你机器上的本地目录，不能从这里{action}；"
            "请在具体分支工作区上操作",
        ) from exc

    async def branch_bases(self) -> dict[str, str]:
        """Current merge target by branch id, for session read models."""
        async with self.db.connection() as conn:
            cur = await conn.execute("SELECT id, base_branch FROM prakta.branches")
            rows = await cur.fetchall()
        return {str(row[0]): str(row[1]) for row in rows}

    async def _project(self, project_id: str) -> dict[str, Any]:
        async with self.db.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute("SELECT * FROM prakta.projects WHERE id = %s", (project_id,))
            row = await cur.fetchone()
        if row is None:
            raise ProjectError("not_found", f"no project {project_id}")
        return row

    async def _branch(self, branch_id: str) -> dict[str, Any]:
        async with self.db.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                f"{_BRANCH_SELECT} WHERE b.id = %s",
                (branch_id,),
            )
            row = await cur.fetchone()
        if row is None:
            raise ProjectError("not_found", f"no branch {branch_id}")
        return row

    @staticmethod
    async def _branch_rows(
        conn: AsyncConnection[Any], project_ids: list[str]
    ) -> list[dict[str, Any]]:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"{_BRANCH_SELECT} WHERE b.project_id = ANY(%s) ORDER BY b.created_at",
            (project_ids,),
        )
        return await cur.fetchall()

    async def _main_machine_id(self) -> str:
        for machine in await self.machines.list_machines():
            if machine["is_main"]:
                return machine["id"]
        raise ProjectError("invalid", "no machine given and no main machine registered")

    @staticmethod
    def _worktrees_root(project: dict[str, Any], handle: MachineHandle) -> str:
        sid = short_id(project["machine_id"], project["path"])
        return handle.expand(f"~/.prakta/worktrees/{_slug(project['name'])}-{sid}")

    async def _published(self, project_id: str) -> dict[str, Any]:
        project = next(p for p in await self.list_projects() if p["id"] == project_id)
        async with self.db.transaction() as conn:
            await notify(conn, TOPIC, {"op": "upsert", "data": project})
        return project

    @staticmethod
    def _project_json(
        row: dict[str, Any],
        all_rows: list[dict[str, Any]],
        machines: dict[str, dict[str, Any]],
        branches: list[dict[str, Any]],
    ) -> dict[str, Any]:
        machine = machines.get(row["machine_id"], {})
        home = machine.get("home")
        label = row["name"]
        if sum(1 for other in all_rows if other["name"] == row["name"]) > 1:
            label = f"{row['name']} ({_display(posixpath.dirname(row['path']), home)})"
        own = [b for b in branches if b["project_id"] == row["id"]]
        sid = short_id(row["machine_id"], row["path"])
        return {
            "id": row["id"],
            "machine_id": row["machine_id"],
            "machine_name": machine.get("name"),
            "name": row["name"],
            "label": label,
            "short_id": sid,
            "path": row["path"],
            "remote_url": row["remote_url"] or None,
            "default_branch": row["default_branch"],
            "check_command": row["check_command"] or None,
            "tier": row["tier"],
            "worktrees_root": f"{home or '~'}/.prakta/worktrees/{_slug(row['name'])}-{sid}",
            "last_active_at": _iso(row["last_active_at"]),
            "last_active_display": None,
            "live_session_ids": [],
            "idle_branch_names": [b["name"] for b in own if b["listed_as"] == "idle"],
            "branch_count": len(own),
        }

    @staticmethod
    def _branch_json(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "name": row["name"],
            "title": row.get("title") or None,
            "listed_as": row["listed_as"],
            "worktree_path": row["worktree_path"],
            "base": row["base_branch"],
            "live_branch": row.get("live_branch"),
            "base_sha": row["base_sha"],
            "head_sha": row["head_sha"],
            "dirty": row["dirty"],
            "ahead": row["ahead"],
            "behind": row["behind"],
            "changes": change_stat(row["added"], row["removed"]),
            "pr_id": f"{row['project_id']}#{row['pr_number']}" if row["pr_number"] else None,
            "session_ids": [],
            "last_active_at": _iso(row["last_active_at"]),
            "last_active_display": None,
        }
