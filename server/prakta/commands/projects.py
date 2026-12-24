"""``project`` and ``branch``: where code is changed."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from typing import Any

from .client import TimedOut
from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import lines, part

MERGE_METHODS = ("squash", "merge", "rebase")
#: Through GitHub: a push, the wait for its answer and a fetch.
MERGE_TIMEOUT = 360
PR_TIMEOUT = 420
CLONE_TIMEOUT = 1800

PROJECT = Param("id", "The project.", required=True, bare=True, shown="PROJECT")
BRANCH = Param(
    "id", "The branch, with its project.", required=True, bare=True, shown="PROJECT/BRANCH"
)
MACHINE = Param("machine", "Its id or name; without it, the main one.")


# -- project -------------------------------------------------------------------------


async def list_projects(here: Here) -> Reply:
    items = (await here.api.get("/api/projects"))["items"]
    return Reply(lines(map(_project_line, items), none="no projects"), items)


async def show_project(here: Here, id: str) -> Reply:
    project = await here.api.get(f"/api/projects/{part(id)}")
    notes = (await here.api.get(f"/api/projects/{part(id)}/notes"))["text"]
    said = [
        _project_line(project),
        f"default branch: {project.get('default_branch') or '-'}",
        f"machine: {project.get('machine_name') or project['machine_id']}",
        "",
        "notes for Bots and Workers:",
        notes.strip() or "(none)",
    ]
    return Reply("\n".join(said), {**project, "notes": notes})


async def add(
    here: Here, path: str = "", url: str = "", name: str = "", machine: str = ""
) -> Reply:
    if not (path or url or name):
        raise CommandError("give --path, --url or --name")
    spec: dict[str, Any] = {"mode": "clone" if url else "path" if path else "new"}
    given = {"remote_url": url, "path": path, "name": name}
    spec |= {key: value for key, value in given.items() if value}
    if machine:
        spec["machine_id"] = await _machine_id(here, machine)
    timeout = CLONE_TIMEOUT if url else 60
    project = await here.api.post("/api/projects", spec, timeout=timeout)
    return Reply(f"added {_project_line(project)}", project)


async def scan(here: Here, machine: str = "", root: str = "") -> Reply:
    machine_id = await _machine_id(here, machine) if machine else ""
    found = (await here.api.get("/api/projects/repo-scan", machine_id=machine_id, root=root))[
        "items"
    ]
    found.sort(key=lambda repo: str(repo.get("last_commit_at") or ""), reverse=True)
    shown = (f"{repo.get('path')}  {repo.get('name') or ''}".rstrip() for repo in found)
    return Reply(lines(shown, none="no repositories that are not projects yet"), found)


async def update_project(here: Here, id: str, notes: str) -> Reply:
    kept = await here.api.put(f"/api/projects/{part(id)}/notes", {"text": notes})
    return Reply(f"saved the notes of {id}", kept)


async def _machine_id(here: Here, wanted: str) -> str:
    machines = (await here.api.get("/api/machines"))["items"]
    for machine in machines:
        if wanted in (machine["id"], machine["name"]):
            return machine["id"]
    raise CommandError(f"no machine {wanted!r}; there are: {', '.join(m['id'] for m in machines)}")


async def list_machines(here: Here) -> Reply:
    items = (await here.api.get("/api/machines"))["items"]
    shown = (
        f"{m['id']}  {m['status']}  {m['name']}{'  (main)' if m['is_main'] else ''}" for m in items
    )
    return Reply(lines(shown, none="no machines"), items)


def _project_line(project: Mapping[str, Any]) -> str:
    return f"{project['id']}  {project.get('path') or project.get('remote_url') or ''}".rstrip()


# -- branch --------------------------------------------------------------------------


def branch_path(id: str) -> str:
    project, slash, branch = id.partition("/")
    if not (slash and project and branch):
        raise CommandError(f"{id!r}: name a branch as <project>/<branch>")
    # Its own slashes stay: the route takes everything up to its next word.
    return f"/api/projects/{part(project)}/branches/{urllib.parse.quote(branch, safe='/@')}"


async def list_branches(here: Here, project: str) -> Reply:
    items = (await here.api.get(f"/api/projects/{part(project)}/branches"))["items"]
    shown = (f"{project}/{b['name']}  {b.get('title') or ''}".rstrip() for b in items)
    return Reply(lines(shown, none="no branches"), items)


async def show_branch(here: Here, id: str) -> Reply:
    status = await here.api.get(f"{branch_path(id)}/status")
    project, _, name = id.partition("/")
    there = (await here.api.get(f"/api/projects/{part(project)}/branches"))["items"]
    folder = next((b.get("worktree_path") for b in there if b["name"] == name), "") or ""
    said = [f"{id}  {status.get('title') or ''}".rstrip()]
    if folder:
        said.append(f"folder: {folder}")
    if status.get("ahead") is not None:
        said.append(
            f"{status['ahead']} ahead of {status.get('base') or 'its base'}, "
            f"{status.get('behind') or 0} behind"
        )
    said.append(f"uncommitted files: {status.get('dirty_count', 0)}")
    if last := status.get("last_commit"):
        said.append(f"last commit: {str(last.get('sha', ''))[:12]} {last.get('subject', '')}")
    if status.get("busy"):
        said.append(f"busy: {status.get('busy_session_id') or 'something runs on it'}")
    if pr := status.get("pr"):
        said.append(
            f"PR #{pr['number']} {pr.get('state', '')}, checks {pr.get('checks', '')}  {pr['url']}"
        )
    return Reply("\n".join(said), {**status, "folder": folder})


async def commit(here: Here, id: str, message: str) -> Reply:
    made = await here.api.post(f"{branch_path(id)}/commit", {"message": message})
    return Reply(
        f"committed {made['files']} file(s) as {made['commit'][:12]} {made['subject']}", made
    )


async def pull_request(here: Here, id: str, title: str = "") -> Reply:
    body = {"title": title} if title else {}
    pr = await here.api.post(f"{branch_path(id)}/pr", body, timeout=PR_TIMEOUT)
    return Reply(f"PR #{pr['number']} {pr.get('state', '')}  {pr['url']}", pr)


async def merge(here: Here, id: str, method: str = "squash") -> Reply:
    try:
        result = await here.api.post(
            f"{branch_path(id)}/merge", {"strategy": method}, timeout=MERGE_TIMEOUT
        )
    except TimedOut:
        raise CommandError(
            f"no answer about the merge of {id}; look at the branch and its PR before you try again"
        ) from None
    if not result.get("merged"):
        conflicts = ", ".join(result.get("conflicts") or []) or "unknown"
        raise CommandError(f"{id} is not merged; conflicts in: {conflicts}")
    via = f"PR #{result['pr_number']}" if result.get("pr_number") else result.get("via") or ""
    return Reply(f"merged {id} ({' '.join(filter(None, (via, result.get('commit'))))})", result)


async def update_branch(here: Here, id: str, title: str) -> Reply:
    branch = await here.api.patch(branch_path(id), {"title": title})
    return Reply(f"{id}  {branch.get('title') or '(no title)'}", branch)


async def delete_branch(here: Here, id: str) -> Reply:
    await here.api.delete(branch_path(id))
    return Reply(f"deleted {id}")


PROJECTS = Noun(
    "project",
    "a Git repository on a machine",
    (
        Command("project", "list", "every project and where it is", list_projects),
        Command(
            "project",
            "show",
            "where it is and what Bots and Workers are told about it",
            show_project,
            (PROJECT,),
        ),
        Command(
            "project",
            "add",
            "add a repository: one that is there, one to clone, or a new one",
            add,
            (
                Param("path", "A checkout on the machine; with --url, where to clone to."),
                Param("url", "What to clone."),
                Param("name", "Its name; alone, a new empty repository."),
                MACHINE,
            ),
        ),
        Command(
            "project",
            "scan",
            "repositories on a machine that are not projects yet",
            scan,
            (MACHINE, Param("root", "Where to look; without it, the home folder.", shown="FOLDER")),
        ),
        Command(
            "project",
            "update",
            "replace the notes every task and Worker in it is given",
            update_project,
            (
                PROJECT,
                Param("notes", "The whole new text, Markdown.", required=True, from_file=True),
            ),
        ),
    ),
)

BRANCHES = Noun(
    "branch",
    "a branch with a folder of its own, named <project>/<branch>",
    (
        Command(
            "branch",
            "list",
            "a project's branches",
            list_branches,
            (Param("project", "The project.", required=True, bare=True),),
        ),
        Command(
            "branch",
            "show",
            "its folder, commits ahead, uncommitted files and PR",
            show_branch,
            (BRANCH,),
        ),
        Command(
            "branch",
            "commit",
            "commit everything in its folder",
            commit,
            (BRANCH, Param("message", "The commit message.", required=True, from_file=True)),
        ),
        Command(
            "branch",
            "pr",
            "push it and open a pull request on GitHub",
            pull_request,
            (BRANCH, Param("title", "Without it, the branch's title.")),
        ),
        Command(
            "branch",
            "merge",
            "merge it into its base, through its open PR if there is one, and clean it up",
            merge,
            (BRANCH, Param("method", "How (squash).", choices=MERGE_METHODS)),
        ),
        Command(
            "branch",
            "update",
            "the title the owner sees; Git's name stays",
            update_branch,
            (BRANCH, Param("title", "An empty one removes it.", required=True)),
        ),
        Command(
            "branch",
            "delete",
            "delete the branch and its folder, uncommitted work too",
            delete_branch,
            (BRANCH,),
        ),
    ),
)

MACHINES = Noun(
    "machine",
    "a computer Workers run on",
    (Command("machine", "list", "every machine and whether it is there", list_machines),),
)
