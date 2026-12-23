"""Outputs: files tasks hand to the owner, and the signed paths that serve them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.routing import Route

from prakta.outputs import OutputConflict, OutputTooLarge, with_pointer
from prakta.plugins import ViewFailed

from .http import (
    ApiError,
    body,
    created,
    error_response,
    no_content,
    ok,
    path,
    query,
    query_bool,
    route,
    text,
)

if TYPE_CHECKING:
    from .facade import Api

#: What an output's file is served with. The sandbox gives it an origin of its
#: own also when it is opened by itself: a page a Bot wrote is never a page of
#: the shell, whose cookies and API it could use.
FILE_HEADERS = {
    "content-security-policy": (
        "sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads; "
        "frame-ancestors 'self'"
    ),
    "x-frame-options": "SAMEORIGIN",
    "referrer-policy": "no-referrer",
    "cache-control": "private, max-age=3600",
    # Its own files are of another origin to a page that has none.
    "access-control-allow-origin": "*",
    "cross-origin-resource-policy": "cross-origin",
}


def _version(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(422, "invalid", "version must be a number") from None


def _places(data: dict[str, Any]) -> list[dict[str, str]]:
    given = data.get("comments") or []
    if not isinstance(given, list):
        raise ApiError(422, "invalid", "comments must be a list")
    places = []
    for item in given:
        if not isinstance(item, dict):
            raise ApiError(422, "invalid", "a comment names a place and says something")
        places.append(
            {
                "place": text(item, "place", required=True) or "",
                "text": text(item, "text", required=True) or "",
                "path": text(item, "path") or "",
            }
        )
    return places


def routes(api: Api) -> list[Route]:
    outputs = api.outputs

    async def list_outputs(request: Request) -> Response:
        session = await api.sessions.get(path(request, "sessionId"))
        return ok({"items": await outputs.of_session(str(session["id"]))})

    async def add_output(request: Request) -> Response:
        session_id = path(request, "sessionId")
        named = {
            "title": query(request, "title") or "",
            "replaces": query(request, "replaces") or "",
        }
        name = query(request, "name")
        if not name:
            raise ApiError(422, "invalid", "name is required")
        try:
            if query_bool(request, "from_worker"):
                view = await outputs.add_from_worker(session_id, name, **named)
            else:
                view = await outputs.add(
                    session_id,
                    name,
                    request.stream(),
                    folder=query_bool(request, "folder"),
                    **named,
                )
        except OutputTooLarge as exc:
            raise ApiError(422, "too_large", str(exc)) from None
        return created(view)

    async def get_output(request: Request) -> Response:
        return ok(await outputs.get(path(request, "outputId")))

    async def update_output(request: Request) -> Response:
        data = await body(request)
        return ok(
            await outputs.rename(
                path(request, "outputId"), text(data, "title", required=True) or ""
            )
        )

    async def delete_output(request: Request) -> Response:
        await outputs.remove(path(request, "outputId"))
        return no_content()

    async def add_version(request: Request) -> Response:
        output_id = path(request, "outputId")
        data = await body(request)
        restore = _version(data.get("restore"))
        try:
            if restore is not None:
                return created(await outputs.restore(output_id, restore))
            words = text(data, "text", required=True)
            base = _version(data.get("base"))
            if base is None:
                raise ApiError(422, "invalid", "base says which version was corrected")
            return created(await outputs.correct(output_id, words or "", base=base))
        except OutputConflict as exc:
            raise ApiError(409, "conflict", str(exc)) from None

    async def comment(request: Request) -> Response:
        data = await body(request)
        return ok(
            await outputs.comment(
                path(request, "outputId"),
                _places(data),
                version=_version(data.get("version")),
                more=text(data, "text") or "",
            )
        )

    async def opened(request: Request) -> Response:
        version = _version(query(request, "version"))
        try:
            return ok(await outputs.open_with_plugin(path(request, "outputId"), version))
        except ViewFailed as exc:
            raise ApiError(422, "plugin_failed", str(exc)) from None

    async def download(request: Request) -> Response:
        version = _version(query(request, "version"))
        file, name = await outputs.download(path(request, "outputId"), version)
        return FileResponse(file, media_type="application/octet-stream", filename=name)

    async def serve(request: Request) -> Response:
        parts = request.path_params
        found = outputs.serve(parts["token"], parts["outputId"], parts["version"], parts["file"])
        if found is None:
            return error_response(404, "not_found", "no such file, or the link has expired")
        if found.page and "comment" in request.query_params:
            return HTMLResponse(with_pointer(found.path.read_bytes()), headers=FILE_HEADERS)
        media_type = found.media_type
        if media_type.startswith("text/") or media_type in ("application/json", "image/svg+xml"):
            media_type += "; charset=utf-8"
        return FileResponse(found.path, media_type=media_type, headers=FILE_HEADERS)

    return [
        route("/api/sessions/{sessionId}/outputs", list_outputs, "GET"),
        route("/api/sessions/{sessionId}/outputs", add_output, "POST"),
        route("/api/outputs/{outputId}", get_output, "GET"),
        route("/api/outputs/{outputId}", update_output, "PATCH"),
        route("/api/outputs/{outputId}", delete_output, "DELETE"),
        route("/api/outputs/{outputId}/versions", add_version, "POST"),
        route("/api/outputs/{outputId}/comments", comment, "POST"),
        route("/api/outputs/{outputId}/opened", opened, "GET"),
        route("/api/outputs/{outputId}/download", download, "GET"),
        Route("/files/{token}/{outputId}/{version}/{file:path}", serve, methods=["GET"]),
    ]
