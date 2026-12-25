"""Pictures the owner sends along with a message."""

# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import BaseRoute

from prakta.routing import MAX_PICTURE, keep_picture, picture_at

from .http import ApiError, created, not_found, path, query, route

if TYPE_CHECKING:
    from .facade import Api

#: Its address names what is in it.
PICTURE_HEADERS = {
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
    "cache-control": "private, max-age=31536000, immutable",
}


async def _reachable(api: Api, session_id: str) -> str:
    """The session a picture is sent to; refused where its Worker is on a
    machine that does not have the file."""
    session = await api.sessions.get(session_id)
    if session["kind"] == "worker" and session.get("project_id"):
        project = await api.projects.get_project(session["project_id"])
        machine = next(
            (m for m in await api.machines.list_machines() if m["id"] == project["machine_id"]),
            None,
        )
        if machine is None or not machine["is_main"]:
            raise ApiError(409, "unsupported", "该 Worker 在其他机器上运行，无法接收图片")
    return str(session["id"])


def routes(api: Api) -> list[BaseRoute]:
    async def add_picture(request: Request) -> Response:
        session_id = query(request, "session_id")
        folder = await _reachable(api, session_id) if session_id else ""
        content = bytearray()
        async for chunk in request.stream():
            content += chunk
            if len(content) > MAX_PICTURE:
                raise ApiError(422, "too_large", f"图片不能超过 {MAX_PICTURE // 1024 // 1024} MB")
        name = query(request, "name") or ""
        return created(await asyncio.to_thread(keep_picture, folder, name, bytes(content)))

    async def get_picture(request: Request) -> Response:
        found = await asyncio.to_thread(picture_at, path(request, "folder"), path(request, "file"))
        if found is None:
            raise not_found("such picture")
        return FileResponse(found[0], media_type=found[1], headers=PICTURE_HEADERS)

    return [
        route("/api/pictures", add_picture, "POST"),
        route("/api/pictures/{folder}/{file}", get_picture, "GET"),
    ]
