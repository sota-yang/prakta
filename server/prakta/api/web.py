"""The built web shell at ``/`` (single-page app) and JSON 404s under ``/api``.

In development Vite serves the shell and proxies ``/api``; the built
``web/shell/dist`` is mounted only when it exists. ``PRAKTA_WEB_DIR``
points elsewhere (an installed copy).
"""

from __future__ import annotations

import os
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import BaseRoute, Mount
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, ExceptionHandler, Message, Receive, Scope, Send

from .http import error_response

REPO_ROOT = Path(__file__).resolve().parents[3]


#: Sent with every response: the shell is never framed by another page.
SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
    (b"referrer-policy", b"same-origin"),
)


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {name.lower() for name, _ in message.get("headers", [])}
                extra = [(n, v) for n, v in SECURITY_HEADERS if n not in names]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, with_headers)


def web_dir() -> Path:
    value = os.environ.get("PRAKTA_WEB_DIR")
    return Path(value).expanduser() if value else REPO_ROOT / "web" / "shell" / "dist"


class SinglePageApp:
    """Static files with ``index.html`` for every other non-API path, so
    client-side routes survive a reload."""

    def __init__(self, directory: Path) -> None:
        self.index = directory / "index.html"
        self.files = StaticFiles(directory=directory, html=True)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path == "/api" or path.startswith("/api/"):
            response: Response = error_response(404, "not_found", "no such endpoint")
            await response(scope, receive, send)
            return
        try:
            await self.files(scope, receive, send)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            await FileResponse(self.index)(scope, receive, send)


def routes() -> list[BaseRoute]:
    directory = web_dir()
    if not (directory / "index.html").is_file():
        return []
    return [Mount("/", app=SinglePageApp(directory))]


async def _not_found(request: Request, exc: Exception) -> Response:
    status = exc.status_code if isinstance(exc, HTTPException) else 404
    if status == 405:
        return error_response(405, "method_not_allowed", "method not allowed")
    return error_response(404, "not_found", "no such endpoint")


def exception_handlers() -> dict[int, ExceptionHandler]:
    return {404: _not_found, 405: _not_found}
