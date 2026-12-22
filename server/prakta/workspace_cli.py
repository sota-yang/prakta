"""``prakta workspace`` verbs: list/status/commit/pr/merge/delete/rename one
branch workspace, named by ``--project`` and ``--branch``.

Thin wrappers over ``/api/projects/{p}/branches/{b}…`` with the owner token,
the same reach as the workspace header in the web shell.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from typing import Any

from .conversation_cli import Client, CliError

MERGE_METHODS = ("squash", "merge", "rebase")
#: A merge through GitHub pushes, waits for gh and fetches; match the server's budget.
MERGE_TIMEOUT = 360
PR_TIMEOUT = 420


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    workspace = commands.add_parser(
        "workspace", help="status/commit/PR/merge/delete/rename a branch workspace"
    )
    sub = workspace.add_subparsers(dest="workspace_command", required=True)

    lst = sub.add_parser("list", help="list a project's branch workspaces")
    lst.add_argument("--project", required=True)
    lst.add_argument("--json", action="store_true")

    def verb(name: str, help_text: str) -> argparse.ArgumentParser:
        parser = sub.add_parser(name, help=help_text)
        parser.add_argument("--project", required=True, help="project id (prakta project list)")
        parser.add_argument("--branch", required=True, help="branch name of the workspace")
        parser.add_argument("--json", action="store_true")
        return parser

    verb("status", "ahead/behind, uncommitted files, last commit and the PR")
    commit = verb("commit", "stage everything in the worktree and commit it")
    commit.add_argument("--message", "-m", required=True)
    pr = verb("pr", "push and open the GitHub pull request (title: the workspace title)")
    pr.add_argument("--title")
    merge = verb("merge", "merge into the base: the open PR if there is one")
    merge.add_argument("--method", choices=MERGE_METHODS, default="squash")
    verb("delete", "delete the worktree and branch (uncommitted work is lost)")
    rename = verb("rename", "set the workspace's display title (the git branch keeps its name)")
    rename.add_argument("--title", required=True, help='new title; "" clears it')


def run(args: argparse.Namespace) -> None:
    try:
        client = Client.from_env()
        command = args.workspace_command
        if command == "list":
            _list(client, args)
        elif command == "status":
            _status(client, args)
        elif command == "commit":
            _commit(client, args)
        elif command == "pr":
            _pr(client, args)
        elif command == "merge":
            merge(client, args.project, args.branch, args.method, args.json)
        elif command == "delete":
            _delete(client, args)
        elif command == "rename":
            _rename(client, args)
        else:  # pragma: no cover - argparse enforces
            raise CliError("unknown workspace command")
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def branch_path(project: str, branch: str) -> str:
    # Branch names keep their slashes: the route matches them lazily.
    return f"/api/projects/{project}/branches/{urllib.parse.quote(branch, safe='/@')}"


def _print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _list(client: Client, args: argparse.Namespace) -> None:
    items = client.get(f"/api/projects/{args.project}/branches")["items"]
    if args.json:
        _print(items)
        return
    for b in items:
        title = b.get("title") or ""
        print(f"{b['name']}  {b.get('listed_as', '')}  {title}".rstrip())


def _status(client: Client, args: argparse.Namespace) -> None:
    status = client.get(f"{branch_path(args.project, args.branch)}/status")
    if args.json:
        _print(status)
        return
    head = status.get("title") or status["name"]
    print(f"# {head}  ({status['name']} ← {status.get('base', '')})")
    if status.get("ahead") is not None:
        print(f"ahead {status['ahead']}  behind {status.get('behind') or 0}")
    print(f"uncommitted: {status.get('dirty_count', 0)}")
    last = status.get("last_commit")
    if last:
        print(f"last commit: {str(last.get('sha', ''))[:12]} {last.get('subject', '')}")
    if status.get("busy"):
        print(f"busy: {status.get('busy_session_id') or 'a run is live here'}")
    pr = status.get("pr")
    if pr:
        print(f"PR #{pr['number']} {pr.get('state', '')} checks {pr.get('checks', '')} {pr['url']}")


def _commit(client: Client, args: argparse.Namespace) -> None:
    result = client.post(
        f"{branch_path(args.project, args.branch)}/commit", {"message": args.message}
    )
    if args.json:
        _print(result)
        return
    print(f"committed {result['files']} file(s) as {result['commit'][:12]} {result['subject']}")


def _pr(client: Client, args: argparse.Namespace) -> None:
    body = {"title": args.title} if args.title else {}
    pr = client.post(f"{branch_path(args.project, args.branch)}/pr", body, timeout=PR_TIMEOUT)
    if args.json:
        _print(pr)
        return
    print(f"PR #{pr['number']} {pr.get('state', '')} {pr['url']}")


def merge(
    client: Client,
    project: str,
    branch: str,
    method: str,
    as_json: bool,
    *,
    timed_out: str = "",
) -> None:
    """Merge ``branch`` into its base; ``prakta worker merge`` is an alias
    that names its session in ``timed_out``."""
    try:
        result = client.post(
            f"{branch_path(project, branch)}/merge", {"strategy": method}, timeout=MERGE_TIMEOUT
        )
    except CliError as exc:
        if not str(exc).startswith("timed out after "):
            raise
        raise CliError(
            timed_out
            or f"merge of branch {branch} timed out; check the branch and its PR before "
            "deciding whether to retry"
        ) from None
    if as_json:
        _print(result)
        return
    if result.get("merged"):
        via = result.get("via", "")
        if result.get("pr_number"):
            via = f"{via} PR #{result['pr_number']}"
        print(f"merged {branch} ({via} {result.get('commit') or ''})".rstrip())
    else:
        conflicts = ", ".join(result.get("conflicts") or [])
        raise CliError(f"{branch} did not merge; conflicts: {conflicts or 'unknown'}")


def _delete(client: Client, args: argparse.Namespace) -> None:
    client.delete(branch_path(args.project, args.branch))
    if args.json:
        print("null")
    else:
        print(f"deleted workspace {args.branch}")


def _rename(client: Client, args: argparse.Namespace) -> None:
    branch = client.patch(branch_path(args.project, args.branch), {"title": args.title})
    if args.json:
        _print(branch)
        return
    print(f"{args.branch}: {branch.get('title') or '(no title)'}")
