"""Projects, branches, worktree files and the first-run repository scan."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from .http import ApiError, body, created, no_content, ok, path, query, query_int, route, text

if TYPE_CHECKING:
    from .facade import Api

MERGE_STRATEGIES = {"merge": "merge", "squash": "squash", "rebase": "rebase"}


def branch_id(request: Request) -> str:
    return f"{path(request, 'projectId')}/{path(request, 'branchName')}"


def merge_view(result: dict[str, Any]) -> dict[str, Any]:
    return {
        **result,
        "commit": result.get("commit"),
        "conflicts": result.get("conflicts") or [],
        "deploy": None,
    }


def routes(api: Api) -> list[BaseRoute]:
    async def list_projects(request: Request) -> Response:
        return ok({"items": await api.projects.list_projects()})

    async def create_project(request: Request) -> Response:
        return created(await api.projects.create_project(await body(request)))

    async def scan_repos(request: Request) -> Response:
        machine_id = query(request, "machine_id")
        found = await api.projects.scan_candidates(machine_id, root=query(request, "root"))
        if machine_id is None:
            with contextlib.suppress(Exception):
                machine_id = (await api.machines.list_machines())[0]["id"]
        for item in found:
            item["machine_id"] = machine_id
        return ok({"items": found})

    async def get_project(request: Request) -> Response:
        return ok(await api.projects.get_project(path(request, "projectId")))

    async def delete_project(request: Request) -> Response:
        await api.projects.delete_project(path(request, "projectId"))
        return no_content()

    async def get_notes(request: Request) -> Response:
        return ok({"text": await api.projects.notes(path(request, "projectId"))})

    async def save_notes(request: Request) -> Response:
        said = text(await body(request), "text") or ""
        try:
            return ok({"text": await api.projects.save_notes(path(request, "projectId"), said)})
        except ValueError as exc:
            raise ApiError(422, "invalid", str(exc)) from None

    async def list_branches(request: Request) -> Response:
        return ok({"items": await api.projects.list_branches(path(request, "projectId"))})

    async def create_branch(request: Request) -> Response:
        data = await body(request)
        branch = await api.projects.create_branch(
            path(request, "projectId"),
            text(data, "name", required=True) or "",
            base=text(data, "base"),
        )
        return created(branch)

    async def delete_branch(request: Request) -> Response:
        await api.projects.delete_branch(branch_id(request))
        return no_content()

    async def update_branch(request: Request) -> Response:
        data = await body(request)
        title = text(data, "title", required=True) or ""
        return ok(await api.projects.rename_workspace(branch_id(request), title))

    async def branch_status(request: Request) -> Response:
        return ok(await api.projects.branch_status(branch_id(request)))

    async def commit_branch(request: Request) -> Response:
        data = await body(request)
        message = text(data, "message", required=True) or ""
        return ok(await api.projects.commit_branch(branch_id(request), message))

    async def open_pull_request(request: Request) -> Response:
        data = await body(request)
        pr = await api.projects.open_pull_request(branch_id(request), title=text(data, "title"))
        return ok(pr)

    async def merge_branch(request: Request) -> Response:
        data = await body(request)
        strategy = text(data, "strategy") or "squash"
        result = await api.workers.merge_branch(
            branch_id(request),
            method=MERGE_STRATEGIES.get(strategy, strategy),
            base=text(data, "base"),
            session_id=text(data, "session_id"),
        )
        return ok(merge_view(result))

    async def branch_sessions(request: Request) -> Response:
        raw_cursor = query(request, "cursor")
        if raw_cursor is not None and not raw_cursor.isdigit():
            raise ApiError(400, "bad_request", "cursor is not one this server issued")
        offset = int(raw_cursor) if raw_cursor else 0
        limit = query_int(request, "limit", 30, low=1, high=100)
        page = await api.sessions.workspace_sessions(
            path(request, "projectId"),
            path(request, "branchName"),
            limit=limit,
            offset=offset,
        )
        return ok(page)

    async def branch_diff(request: Request) -> Response:
        return ok(await api.projects.diff(branch_id(request)))

    async def branch_files(request: Request) -> Response:
        return ok(await api.projects.branch_files(branch_id(request)))

    async def branch_file(request: Request) -> Response:
        return ok(await api.projects.branch_file(branch_id(request), path(request, "path")))

    async def write_branch_file(request: Request) -> Response:
        data = await body(request)
        content = text(data, "content", required=True) or ""
        base_sha = text(data, "base_sha")
        force = data.get("force") is True
        written = await api.projects.write_branch_file(
            branch_id(request), path(request, "path"), content, base_sha, force=force
        )
        return ok(written)

    project = "/api/projects/{projectId}"
    branch = project + "/branches/{branchName:lazy}"
    return [
        route("/api/projects", list_projects, "GET"),
        route("/api/projects", create_project, "POST"),
        route("/api/projects/repo-scan", scan_repos, "GET"),
        route(project, get_project, "GET"),
        route(project, delete_project, "DELETE"),
        route(project + "/notes", get_notes, "GET"),
        route(project + "/notes", save_notes, "PUT"),
        route(project + "/branches", list_branches, "GET"),
        route(project + "/branches", create_branch, "POST"),
        route(branch + "/merge", merge_branch, "POST"),
        route(branch + "/commit", commit_branch, "POST"),
        route(branch + "/pr", open_pull_request, "POST"),
        route(branch + "/status", branch_status, "GET"),
        route(branch + "/diff", branch_diff, "GET"),
        route(branch + "/files/{path:path}", branch_file, "GET"),
        route(branch + "/files/{path:path}", write_branch_file, "PUT"),
        route(branch + "/files", branch_files, "GET"),
        route(branch + "/sessions", branch_sessions, "GET"),
        route(branch, delete_branch, "DELETE"),
        route(branch, update_branch, "PATCH"),
    ]
