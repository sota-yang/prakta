"""Request parsing, responses and the error mapping every route shares.

Facades signal refusals with exceptions; :func:`endpoint` turns them into the
contract's ``{"error": {"code", "message", "details?"}}`` bodies.
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from starlette.convertors import Convertor, register_url_convertor
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from prakta.agents import AgentExists, RevertConflict
from prakta.auth import signed_in
from prakta.machines import MachineError, MachineOffline
from prakta.ops import OpsError
from prakta.plugins import MarketError, PluginConflict
from prakta.projects import ProjectError
from prakta.setup import CannotUndo

log = logging.getLogger("prakta.api")

Handler = Callable[[Request], Awaitable[Response]]

PROJECT_STATUS = {
    "not_found": 404,
    "conflict": 409,
    "dirty": 409,
    "busy": 409,
    "workspace_gone": 409,
    "clean": 409,
    "merge_refused": 409,
    "invalid": 422,
}


class LazyPathConvertor(Convertor[str]):
    """A path parameter that may contain ``/`` (branch names, file ids)
    followed by more fixed segments; matches as little as possible."""

    regex = ".+?"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("lazy", LazyPathConvertor())


class ApiError(Exception):
    """A refusal raised by the api layer itself."""

    def __init__(
        self, status: int, code: str, message: str, details: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def owner_only(request: Request) -> None:
    """Refuse what the owner must do in person. This keeps a Bot that answers
    its owner from doing it with the command line in the ordinary course; one
    that goes looking for a session can still get one."""
    if not signed_in(request):
        raise ApiError(403, "forbidden", "only the owner can do this, on the web page")


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"no {what}")


def error_response(
    status: int, code: str, message: str, details: list[dict[str, Any]] | None = None
) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if details:
        body["details"] = details
    return JSONResponse({"error": body}, status_code=status)


def _message(exc: BaseException) -> str:
    if isinstance(exc, KeyError) and exc.args:
        return f"not found: {exc.args[0]}"
    return str(exc) or type(exc).__name__


def map_error(exc: Exception) -> JSONResponse:
    """The response for an exception a facade raised."""
    if isinstance(exc, ApiError):
        return error_response(exc.status, exc.code, exc.message, exc.details)
    if isinstance(exc, UniqueViolation):
        return error_response(409, "conflict", "a record with that identity already exists")
    if isinstance(exc, ForeignKeyViolation):
        return error_response(422, "invalid", "a referenced record does not exist")
    if isinstance(exc, ProjectError):
        details = [exc.details] if exc.details else None
        return error_response(PROJECT_STATUS.get(exc.code, 422), exc.code, exc.message, details)
    if isinstance(exc, MachineOffline):
        return error_response(503, "machine_offline", _message(exc))
    if isinstance(exc, MachineError):
        status = 404 if exc.code == "not_found" else 422
        return error_response(status, exc.code, exc.message, [exc.details] if exc.details else None)
    if isinstance(exc, PluginConflict | RevertConflict | AgentExists | OpsError):
        return error_response(409, "conflict", _message(exc))
    if isinstance(exc, CannotUndo):
        return error_response(409, exc.code, _message(exc))
    if isinstance(exc, LookupError):
        return error_response(404, "not_found", _message(exc))
    if isinstance(exc, MarketError):
        return error_response(422, "market_error", _message(exc))
    if isinstance(exc, ValueError):
        return error_response(422, "invalid", _message(exc))
    if isinstance(exc, NotImplementedError):
        return error_response(501, "not_implemented", "not available yet")
    log.exception("api: unhandled error", exc_info=exc)
    return error_response(500, "internal", "internal error")


def endpoint(handler: Handler) -> Handler:
    """Wrap a route handler with the error mapping."""

    @functools.wraps(handler)
    async def run(request: Request) -> Response:
        try:
            return await handler(request)
        except Exception as exc:  # noqa: BLE001 -- every refusal becomes an error body
            return map_error(exc)

    return run


def route(path: str, handler: Handler, method: str) -> Route:
    return Route(path, endpoint(handler), methods=[method])


def ok(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status)


def created(body: Any) -> JSONResponse:
    return JSONResponse(body, status_code=201)


def no_content() -> Response:
    return Response(status_code=204)


async def body(request: Request) -> dict[str, Any]:
    """The JSON object body; a missing body is ``{}``."""
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ApiError(400, "bad_request", "the body must be JSON") from None
    if not isinstance(data, dict):
        raise ApiError(400, "bad_request", "the body must be a JSON object")
    return data


def text(data: Mapping[str, Any], key: str, *, required: bool = False) -> str | None:
    value = data.get(key)
    if value is None:
        if required:
            raise ApiError(422, "invalid", f"{key} is required")
        return None
    if not isinstance(value, str):
        raise ApiError(422, "invalid", f"{key} must be a string")
    return value


def path(request: Request, name: str) -> str:
    return str(request.path_params[name])


def query(request: Request, name: str) -> str | None:
    value = request.query_params.get(name)
    return value if value else None


def query_int(request: Request, name: str, default: int, *, low: int, high: int) -> int:
    value = request.query_params.get(name)
    if not value:
        return default
    try:
        number = int(value)
    except ValueError:
        raise ApiError(400, "bad_request", f"{name} must be an integer") from None
    if not low <= number <= high:
        raise ApiError(400, "bad_request", f"{name} must be between {low} and {high}")
    return number


def query_bool(request: Request, name: str) -> bool:
    return (request.query_params.get(name) or "").lower() in ("1", "true", "yes")
