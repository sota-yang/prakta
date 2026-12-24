"""The ``/api`` guard middleware and the auth/health routes."""

from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route
from starlette.types import ASGIApp, Receive, Scope, Send

if TYPE_CHECKING:
    from .facade import Auth

OPEN_PREFIXES = ("/api/auth/",)
OPEN_PATHS = frozenset({"/api/health"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

#: Failed logins per client before the endpoint refuses further attempts.
LOGIN_MAX_FAILURES = 10
LOGIN_WINDOW_SECONDS = 15 * 60


class LoginThrottle:
    """Sliding-window failure counter keyed by client address.

    The owner token is 256-bit, but the unauthenticated login endpoint must
    not be an unlimited guessing oracle. Single-process state is enough for
    Prakta's deployment; a successful login clears the window.
    """

    def __init__(
        self, *, max_failures: int = LOGIN_MAX_FAILURES, window: float = LOGIN_WINDOW_SECONDS
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def allowed(self, key: str, now: float | None = None) -> bool:
        clock = time.monotonic() if now is None else now
        hits = self._failures[key]
        cutoff = clock - self.window
        while hits and hits[0] < cutoff:
            hits.popleft()
        return len(hits) < self.max_failures

    def failure(self, key: str, now: float | None = None) -> None:
        clock = time.monotonic() if now is None else now
        self._failures[key].append(clock)

    def success(self, key: str) -> None:
        self._failures.pop(key, None)


def client_key(request: Request) -> str:
    """The address to throttle by: the peer, unless a trusted proxy is the
    direct peer (Prakta binds loopback by default, so XFF is not trusted)."""
    client = request.client
    return client.host if client else "?"


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def unauthorized() -> JSONResponse:
    return error(401, "unauthorized", "missing or invalid credentials")


def same_origin(connection: HTTPConnection) -> bool:
    """No ``Origin`` header, or one naming the host the request came to.

    A session cookie is SameSite=Strict, but every port of ``localhost`` is
    the same site: a page served elsewhere on the machine would still send
    it. Browsers always send ``Origin`` on WebSocket handshakes and
    cross-origin POSTs, so a mismatch marks a request from another page.
    """
    origin = connection.headers.get("origin")
    if origin is None:
        return True
    hosts = {connection.headers.get("host")}
    # X-Forwarded-Host is only honoured from a local reverse proxy; a direct
    # remote client can set it to any value to satisfy the check. ``client``
    # is None for in-process test transports.
    client = connection.client
    if client is None or client.host in {"127.0.0.1", "::1", "localhost"}:
        hosts.add(connection.headers.get("x-forwarded-host"))
    return urlsplit(origin).netloc in hosts - {None}


def signed_in(connection: HTTPConnection) -> bool:
    """Whether a browser session sent this request, not the owner token. The
    token is what Prakta's own command line sends, and so every Bot that
    answers its owner."""
    return bool(getattr(connection.state, "signed_in", False))


class AuthMiddleware:
    """Rejects ``/api`` requests without a session cookie or bearer token.

    HTTP gets a ``401`` error body; a cookie-authenticated unsafe request
    from another origin gets ``403``. A WebSocket under ``/api`` needs the
    cookie (a bearer header is not accepted there) and the same origin, and
    is refused before the handshake completes.
    """

    def __init__(self, app: ASGIApp, *, auth: Auth, open_paths: tuple[str, ...] = ()) -> None:
        self.app = app
        self.auth = auth
        self.open_exact = OPEN_PATHS | {p for p in open_paths if not p.endswith("/")}
        self.open_prefixes = OPEN_PREFIXES + tuple(p for p in open_paths if p.endswith("/"))

    def guarded(self, path: str) -> bool:
        if path != "/api" and not path.startswith("/api/"):
            return False
        if any(part in (".", "..") for part in path.split("/")):
            return True  # never let ``/api/auth/../x`` match an open prefix
        if path in self.open_exact:
            return False
        return not path.startswith(self.open_prefixes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or not self.guarded(scope["path"]):
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        cookie = connection.cookies.get(self.auth.cookie_name())
        if scope["type"] == "websocket":
            if cookie and same_origin(connection) and await self.auth.verify_session(cookie):
                await self.app(scope, receive, send)
            elif "websocket.http.response" in scope.get("extensions", {}):
                await unauthorized()(scope, receive, send)
            else:
                await send({"type": "websocket.close", "code": 1008})
            return
        authorization = connection.headers.get("authorization")
        if authorization and await self.auth.authenticate(cookie=None, authorization=authorization):
            await self.app(scope, receive, send)
        elif cookie and await self.auth.verify_session(cookie):
            if scope["method"] in SAFE_METHODS or same_origin(connection):
                connection.state.signed_in = True
                await self.app(scope, receive, send)
            else:
                await error(403, "forbidden", "cross-origin request refused")(scope, receive, send)
        else:
            await unauthorized()(scope, receive, send)


def auth_routes(auth: Auth, throttle: LoginThrottle | None = None) -> list[BaseRoute]:
    throttle = throttle or LoginThrottle()

    async def login(request: Request) -> Response:
        key = client_key(request)
        if not throttle.allowed(key):
            return error(429, "too_many_attempts", "too many failed logins; try again later")
        try:
            body: Any = json.loads(await request.body())
        except ValueError:
            return error(400, "bad_request", "the body must be JSON")
        token = body.get("token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            return error(400, "bad_request", "token is required")
        session_id = await auth.login(token)
        if session_id is None:
            throttle.failure(key)
            return unauthorized()
        throttle.success(key)
        response = JSONResponse({"authenticated": True, "owner": auth.owner()})
        response.set_cookie(
            auth.cookie_name(),
            session_id,
            **auth.cookie_attributes(https=request.url.scheme == "https"),
        )
        return response

    async def logout(request: Request) -> Response:
        cookie = request.cookies.get(auth.cookie_name())
        if cookie:
            await auth.logout(cookie)
        response = Response(status_code=204)
        attributes = auth.cookie_attributes(https=request.url.scheme == "https")
        response.delete_cookie(
            auth.cookie_name(),
            path=attributes["path"],
            secure=attributes["secure"],
            httponly=attributes["httponly"],
            samesite=attributes["samesite"],
        )
        return response

    async def session(request: Request) -> Response:
        ok = await auth.authenticate(
            cookie=request.cookies.get(auth.cookie_name()),
            authorization=request.headers.get("authorization"),
        )
        return JSONResponse({"authenticated": ok, "owner": auth.owner() if ok else None})

    async def health(_request: Request) -> Response:
        return JSONResponse({"ok": True})

    return [
        Route("/api/auth/login", login, methods=["POST"]),
        Route("/api/auth/logout", logout, methods=["POST"]),
        Route("/api/auth/session", session, methods=["GET"]),
        Route("/api/health", health, methods=["GET"]),
    ]
