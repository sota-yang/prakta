"""The HTTP API as commands use it: over the network for the command line, over
the app itself for a tool. Refusals come as :class:`ApiError` with a text that
can be shown, without the secrets it might repeat.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from prakta import config
from prakta.config import URL_ENV

DEFAULT_URL = "http://127.0.0.1:7820"
TIMEOUT = 60.0


class ApiError(Exception):
    """The server's answer was no, or there was none."""

    def __init__(self, message: str, *, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class TimedOut(ApiError):
    """No answer in time; the server may still be at it."""


class Client:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    @classmethod
    def from_env(cls) -> Client:
        """To the running server with the owner's token, never through a proxy."""
        token = owner_token(config.secrets_path())
        url = (os.environ.get(URL_ENV) or DEFAULT_URL).rstrip("/")
        return cls(
            httpx.AsyncClient(
                base_url=url, headers={"Authorization": f"Bearer {token}"}, trust_env=False
            )
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def get(self, path: str, **params: Any) -> Any:
        return _json(await self._send("GET", path, params=params))

    async def post(
        self, path: str, body: Mapping[str, Any] | None = None, *, timeout: float = TIMEOUT
    ) -> Any:
        return _json(await self._send("POST", path, body=body or {}, timeout=timeout))

    async def patch(self, path: str, body: Mapping[str, Any]) -> Any:
        return _json(await self._send("PATCH", path, body=body))

    async def put(self, path: str, body: Mapping[str, Any]) -> Any:
        return _json(await self._send("PUT", path, body=body))

    async def delete(self, path: str) -> None:
        await self._send("DELETE", path)

    async def upload(
        self, path: str, data: bytes, params: Mapping[str, Any], *, timeout: float = TIMEOUT
    ) -> Any:
        return _json(await self._send("POST", path, params=params, data=data, timeout=timeout))

    async def download(
        self, path: str, params: Mapping[str, Any], *, timeout: float = TIMEOUT
    ) -> bytes:
        return await self._send("GET", path, params=params, timeout=timeout)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
        data: bytes | None = None,
        timeout: float = TIMEOUT,
    ) -> bytes:
        url = self._http.base_url
        try:
            response = await self._http.request(
                method,
                path,
                params={k: str(v) for k, v in (params or {}).items() if v not in (None, "")},
                json=body,
                content=data,
                headers={"Content-Type": "application/octet-stream"} if data is not None else None,
                timeout=timeout,
            )
        except httpx.ConnectError as exc:
            raise ApiError(
                f"cannot reach Prakta at {url} ({exc}); is the server running? Set {URL_ENV}"
            ) from None
        except httpx.TimeoutException:
            raise TimedOut(
                f"no answer from Prakta after {timeout:g}s; it may still be at it, so look "
                "before you try again"
            ) from None
        except httpx.HTTPError as exc:
            raise ApiError(f"the connection to Prakta at {url} broke ({exc})") from None
        if response.is_success:
            return response.content
        message, code = _refusal(response)
        if response.status_code == 404:
            message = f"not found: {message}"
        raise ApiError(message, status=response.status_code, code=code)


def _json(raw: bytes) -> Any:
    return json.loads(raw) if raw.strip() else None


# -- the owner's token ------------------------------------------------------------


def read_secrets(path: Path) -> dict[str, Any]:
    """The secrets file; never creates one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ApiError(f"no secrets file at {path}; has `prakta serve` run here?") from None
    except PermissionError:
        raise ApiError(
            f"cannot read {path}: `prakta` works only in the owner's own shells"
        ) from None
    except (OSError, ValueError) as exc:
        raise ApiError(f"cannot read {path}: {exc}") from None
    return data if isinstance(data, dict) else {}


def owner_token(path: Path) -> str:
    token = read_secrets(path).get("owner_token")
    if not isinstance(token, str) or not token:
        raise ApiError(f"{path} holds no owner token; run `prakta token`")
    return token


# -- refusals -----------------------------------------------------------------------

_SECRET_KEY = re.compile(
    r"token|secret|password|passwd|authorization|credential|api[_-]?key", re.IGNORECASE
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(token|secret|password|passwd|authorization|credential|api[_-]?key)"
    r"(\s*[:=]\s*)([^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+")
_URL_USERINFO = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/\s@]+@", re.IGNORECASE)


def _refusal(response: httpx.Response) -> tuple[str, str]:
    """What the server said and its code."""
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, str):
        return _without_secrets(error), ""
    if not isinstance(error, dict):
        return f"{response.status_code} {_without_secrets(response.reason_phrase)}", ""
    message = _without_secrets(str(error.get("message") or response.reason_phrase))
    if details := error.get("details"):
        message += f" {json.dumps(_safe(details), ensure_ascii=False)}"
    return message, str(error.get("code") or "")


def _safe(value: Any, key: str = "") -> Any:
    if key and _SECRET_KEY.search(key):
        return "[redacted]"
    if isinstance(value, Mapping):
        return {str(k): _safe(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_safe(item) for item in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return _without_secrets(str(value))


def _without_secrets(text: str) -> str:
    text = _SECRET_ASSIGNMENT.sub(r"\1\2[redacted]", text)
    text = _BEARER.sub(r"\1 [redacted]", text)
    return _URL_USERINFO.sub(r"\g<scheme>[redacted]@", text)
