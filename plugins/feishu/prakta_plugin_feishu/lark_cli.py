# ruff: noqa: RUF001
"""The official ``lark-cli``: it keeps the owner's login and refreshes it, so
the plugin never handles a user's tokens, and it is what the Bots work with in
Feishu, as the owner or as the bot.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol

from .api import FeishuError

log = logging.getLogger("prakta_plugin_feishu")

#: ``(argv, stdin) -> (exit code, stdout, stderr)``
Runner = Callable[[list[str], str], Awaitable[tuple[int, str, str]]]
#: Open Platform codes for "too many requests".
RATE_LIMIT_CODES = frozenset({99991400, 230020})
#: Open Platform codes for a user's login that is no longer good.
EXPIRED_CODES = frozenset({99991668, 99991677})
#: Exit code of a program that is not there.
NOT_FOUND = 127
#: The bot's credentials; its skill passes it, the owner's own stays active.
BOT_PROFILE = "prakta-feishu"
MISSING = "这台机器上没有安装飞书的命令行工具 {command}，可以让主 Bot 安装"


class RateLimited(FeishuError):
    """The platform asked us to slow down."""


class SignedOut(FeishuError):
    """The owner is not signed in; ``expired`` when they were."""

    def __init__(self, code: int, msg: str, *, expired: bool) -> None:
        super().__init__(code, msg)
        self.expired = expired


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
            # A pipe only for something to say: uvloop fails when the program ends
            # before an empty one is closed.
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except FileNotFoundError:
        return NOT_FOUND, "", f"{argv[0]}: command not found"
    try:
        out, err = await process.communicate(stdin.encode() if stdin else None)
    except asyncio.CancelledError:
        # communicate() cancellation leaves the child running.
        await _kill(process)
        raise
    return process.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def _kill(process: asyncio.subprocess.Process) -> None:
    """npm's lark-cli is a wrapper that starts the program: end both."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await process.wait()


def command_of(settings: Mapping[str, Any]) -> str:
    return str(settings.get("lark_cli") or "lark-cli")


async def own_profile(settings: Mapping[str, Any], run: Runner = run_command) -> str | None:
    """The owner's profile: the one set, else the active one that is not the
    bot's; ``None`` when there is none."""
    if chosen := str(settings.get("lark_cli_profile") or ""):
        return chosen
    command = command_of(settings)
    code, out, _ = await run([command, "profile", "list"], "")
    if code == NOT_FOUND:
        raise RuntimeError(MISSING.format(command=command))
    try:
        listed = json.loads(out)
    except ValueError:
        return None
    if not isinstance(listed, list):  # an error
        return None
    names = [
        str(p.get("name"))
        for p in sorted(listed, key=lambda p: not p.get("active"))
        if p.get("name") != BOT_PROFILE
    ]
    return names[0] if names else None


def _error(code: int, msg: str, kind: str = "") -> FeishuError:
    if code in EXPIRED_CODES or kind.startswith("authentication"):
        return SignedOut(code, msg, expired="missing" not in kind)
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


async def keep_bot_profile(
    app_id: str,
    app_secret: str,
    *,
    brand: str = "feishu",
    command: str = "lark-cli",
    run: Runner = run_command,
) -> None:
    """Give lark-cli the bot's credentials, also when they changed. The channel
    works without it."""
    argv = [command, "config", "init", "--name", BOT_PROFILE, "--app-id", app_id]
    code, _, _ = await run([*argv, "--app-secret-stdin", "--brand", brand], app_secret)
    if code:
        log.warning("feishu: %s did not take the bot's credentials (exit %s)", command, code)


async def follow_command(argv: list[str], on_line: Callable[[str], None]) -> tuple[int, str]:
    """Run ``argv`` to its end, handing over each line as it is printed;
    ``(exit code, all it printed)``."""
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    assert process.stdout is not None
    said = []
    try:
        async for raw in process.stdout:
            said.append(raw.decode(errors="replace"))
            on_line(said[-1])
        return await process.wait(), "".join(said)
    except asyncio.CancelledError:
        await _kill(process)
        raise
