"""What Bots remember: the owner reads, corrects, adds to and forgets it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .http import ApiError, body, created, no_content, ok, path, query, route, text

if TYPE_CHECKING:
    from .facade import Api

#: How many of the conversations that used a memory are named.
USES_SHOWN = 8


def routes(api: Api) -> list[Route]:
    memories = api.memories

    async def with_titles(view: dict[str, Any]) -> dict[str, Any]:
        uses = []
        for use in view["uses"][:USES_SHOWN]:
            try:
                session = await api.sessions.get(use["session_id"])
            except KeyError:
                continue
            uses.append({**use, "title": session["title"]})
        return {**view, "uses": uses}

    async def list_memories(request: Request) -> Response:
        found = await memories.list(path(request, "agentId"), query=query(request, "q") or "")
        return ok(found)

    async def create_memory(request: Request) -> Response:
        data = await body(request)
        view = await memories.create(
            path(request, "agentId"),
            text(data, "text", required=True) or "",
            title=text(data, "title") or "",
            folder=text(data, "folder") or "",
        )
        return created(await with_titles(view))

    async def get_memory(request: Request) -> Response:
        view = await memories.get(path(request, "agentId"), path(request, "file"))
        return ok(await with_titles(view))

    async def update_memory(request: Request) -> Response:
        data = await body(request)
        view = await memories.update(
            path(request, "agentId"),
            path(request, "file"),
            title=text(data, "title"),
            text=text(data, "text"),
            folder=text(data, "folder"),
        )
        return ok(await with_titles(view))

    async def delete_memory(request: Request) -> Response:
        await memories.forget(path(request, "agentId"), [path(request, "file")])
        return no_content()

    async def forget_memories(request: Request) -> Response:
        files = (await body(request)).get("files")
        if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
            raise ApiError(422, "invalid", "files must be a list of file names")
        return ok({"forgotten": await memories.forget(path(request, "agentId"), files)})

    async def keep_memory(request: Request) -> Response:
        view = await memories.keep(path(request, "agentId"), path(request, "file"))
        return ok(await with_titles(view))

    async def session_memories(request: Request) -> Response:
        return ok({"items": await memories.of_session(path(request, "sessionId"))})

    return [
        route("/api/agents/{agentId}/memories", list_memories, "GET"),
        route("/api/agents/{agentId}/memories", create_memory, "POST"),
        route("/api/agents/{agentId}/forgotten-memories", forget_memories, "POST"),
        route("/api/agents/{agentId}/memories/{file}", get_memory, "GET"),
        route("/api/agents/{agentId}/memories/{file}", update_memory, "PATCH"),
        route("/api/agents/{agentId}/memories/{file}", delete_memory, "DELETE"),
        route("/api/agents/{agentId}/memories/{file}/keep", keep_memory, "POST"),
        route("/api/sessions/{sessionId}/memories", session_memories, "GET"),
    ]
