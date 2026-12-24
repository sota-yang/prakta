"""Tasks: what the owner follows."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from prakta.tasks import STATES

from . import sessions_routes
from .http import ApiError, body, created, ok, path, query, query_bool, query_int, route, text

if TYPE_CHECKING:
    from .facade import Api


def _flag(data: dict[str, Any], key: str) -> bool | None:
    value = data.get(key)
    if value is not None and not isinstance(value, bool):
        raise ApiError(422, "invalid", f"{key} must be true or false")
    return value


def routes(api: Api) -> list[Route]:
    async def list_tasks(request: Request) -> Response:
        states = [s for s in (query(request, "state") or "").split(",") if s]
        if unknown := set(states) - set(STATES):
            raise ApiError(422, "invalid", f"unknown state {', '.join(sorted(unknown))}")
        return ok(
            await api.tasks.list_tasks(
                states=states,
                following=query_bool(request, "following"),
                archived=query_bool(request, "archived"),
                agent_id=query(request, "bot_id") or "",
                project_id=query(request, "project_id") or "",
                query=query(request, "q") or "",
                cursor=query(request, "cursor") or "",
                limit=query_int(request, "limit", 50, low=1, high=200),
            )
        )

    async def open_task(request: Request) -> Response:
        data = await body(request)
        asked_in = text(data, "asked_in") or ""
        if asked_in and (await _conversation(api, asked_in))["outsider"]:
            raise ApiError(
                422,
                "invalid",
                "that chat includes people other than the owner; the owner has to agree first",
            )
        project_id = text(data, "project_id") or ""
        if project_id:
            await api.projects.get_project(project_id)
        task = await api.tasks.open(
            text(data, "prompt", required=True) or "",
            agent_id=text(data, "bot_id"),
            title=text(data, "title") or "",
            project_id=project_id,
            asked_in=asked_in,
            model=sessions_routes.check_model(api, text(data, "model")) or "",
            effort=sessions_routes.check_effort(text(data, "effort")) or "",
        )
        return created(task)

    async def get_task(request: Request) -> Response:
        return ok(await api.tasks.get(path(request, "taskId")))

    async def update_task(request: Request) -> Response:
        task_id = path(request, "taskId")
        data = await body(request)
        if bot := text(data, "bot_id"):
            await api.tasks.hand_over(task_id, bot)
        return ok(
            await api.tasks.update(
                task_id,
                title=text(data, "title"),
                pinned=_flag(data, "pinned"),
                archived=_flag(data, "archived"),
                seen=_flag(data, "seen"),
            )
        )

    async def stop_task(request: Request) -> Response:
        ended = await api.tasks.stop_work(path(request, "taskId"))
        if ended is None:
            raise ApiError(409, "not_running", "the task is not running")
        return ok({"items": [{"id": id, "goes_on": why or None} for id, why in ended.items()]})

    return [
        route("/api/tasks", list_tasks, "GET"),
        route("/api/tasks", open_task, "POST"),
        route("/api/tasks/{taskId}", get_task, "GET"),
        route("/api/tasks/{taskId}", update_task, "PATCH"),
        route("/api/tasks/{taskId}/stop", stop_task, "POST"),
    ]


async def _conversation(api: Api, conversation_id: str) -> dict[str, Any]:
    try:
        return await api.routing.conversation(conversation_id)
    except KeyError:
        raise ApiError(422, "invalid", f"conversation {conversation_id!r} does not exist") from None
