"""Open API calls as the owner, through the official ``lark-cli``.

lark-cli holds the owner's login (``lark-cli auth login``) and refreshes the
user access token, so the plugin never handles OAuth tokens: each call is
``lark-cli api <METHOD> <path> --as user``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

#: ``(argv, stdin) -> (exit code, stdout, stderr)``
Runner = Callable[[list[str], str], Awaitable[tuple[int, str, str]]]
#: Open Platform codes for "too many requests".
RATE_LIMIT_CODES = frozenset({99991400, 230020})


class FeishuError(Exception):
    """An Open Platform call failed (``code`` is the platform's, or -1)."""

    def __init__(self, code: int, msg: str) -> None:
        super().__init__(f"{code}: {msg}")
        self.code = code
        self.msg = msg


class RateLimited(FeishuError):
    """The platform asked us to slow down."""


class OpenApi(Protocol):
    """What the channel calls; tests pass a fake."""

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call ``path`` (``/open-apis/...``) as the owner and return the
        response's ``data``; raise :class:`FeishuError` on failure."""
        ...


async def run_command(argv: list[str], stdin: str) -> tuple[int, str, str]:
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return 127, "", f"{argv[0]}: command not found"
    try:
        out, err = await process.communicate(stdin.encode())
    except asyncio.CancelledError:
        # communicate() cancellation leaves the child running; stop it so a
        # shutdown cannot orphan a lark-cli process.
        process.kill()
        await process.wait()
        raise
    return process.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


def _error(code: int, msg: str, kind: str = "") -> FeishuError:
    limited = code in RATE_LIMIT_CODES or code == 429 or "rate" in kind
    return (RateLimited if limited else FeishuError)(code, msg)


def _unwrap(body: dict[str, Any]) -> dict[str, Any]:
    """The Open API ``data`` from a raw body (``{"code": 0, "data": …}``)."""
    if body.get("code") not in (0, None):
        raise _error(int(body["code"]), str(body.get("msg") or ""))
    data = body.get("data")
    return data if isinstance(data, dict) else {}


def _parse(exit_code: int, out: str, err: str) -> dict[str, Any]:
    """lark-cli prints ``{"ok": true, "data": …}`` on stdout, or an error
    envelope on stderr. Its ``data`` may itself be the raw Open API body;
    both shapes are accepted."""
    for text in (out, err):
        try:
            body = json.loads(text)
        except ValueError:
            continue
        if not isinstance(body, dict):
            continue
        if body.get("ok") is False or "error" in body:
            error = body.get("error") or {}
            kind = f"{error.get('type', '')} {error.get('subtype', '')}".lower()
            raise _error(int(error.get("code") or -1), str(error.get("message") or error), kind)
        if exit_code != 0:
            continue
        if "ok" not in body:
            return _unwrap(body)
        data = body.get("data")
        if isinstance(data, dict) and "code" in data and ("data" in data or "msg" in data):
            return _unwrap(data)
        return data if isinstance(data, dict) else {}
    raise FeishuError(-1, (err or out).strip()[:300] or f"lark-cli exited {exit_code}")


class LarkCliApi:
    def __init__(
        self, *, command: str = "lark-cli", profile: str = "", run: Runner = run_command
    ) -> None:
        self._prefix = [command, *(["--profile", profile] if profile else [])]
        self._run = run

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        argv = [*self._prefix, "api", method, path, "--as", "user", "--format", "json"]
        if query:
            argv += ["--params", json.dumps(query, ensure_ascii=False)]
        if body is not None:
            argv += ["--data", "-"]
        stdin = json.dumps(body, ensure_ascii=False) if body is not None else ""
        return _parse(*await self._run(argv, stdin))
