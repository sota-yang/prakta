"""The main Bot sets up one Bot, plugin or skill beside its page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from .http import body, ok, path, route, text

if TYPE_CHECKING:
    from .facade import Api


def routes(api: Api) -> list[BaseRoute]:
    async def get_setup(request: Request) -> Response:
        return ok(await api.setup.get(path(request, "kind"), path(request, "subjectId")))

    async def send_message(request: Request) -> Response:
        said = text(await body(request), "text") or ""
        kind, subject_id = path(request, "kind"), path(request, "subjectId")
        return ok(await api.setup.send(kind, subject_id, said))

    async def undo_change(request: Request) -> Response:
        return ok(await api.setup.undo(path(request, "changeId")))

    return [
        route("/api/setup/changes/{changeId}/undo", undo_change, "POST"),
        route("/api/setup/{kind}/{subjectId}", get_setup, "GET"),
        route("/api/setup/{kind}/{subjectId}/messages", send_message, "POST"),
    ]
