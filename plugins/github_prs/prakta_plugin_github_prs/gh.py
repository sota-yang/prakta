# ruff: noqa: RUF001
"""Running the ``gh`` CLI on a machine and reading what it prints."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import prakta_sdk

#: Keep gh from prompting, colouring or checking for its own updates.
GH_ENV = {"GH_PROMPT_DISABLED": "1", "NO_COLOR": "1", "GH_NO_UPDATE_NOTIFIER": "1"}


#: What ``gh`` exits with when nobody is logged in.
NOT_LOGGED_IN = 4


CHECK_SECONDS = 10.0


class GhError(RuntimeError):
    """``gh`` exited non-zero; the message carries what it printed."""

    def __init__(self, args: Sequence[str], code: int, output: str) -> None:
        super().__init__(
            "这台机器上的 gh 没有登录 GitHub：运行 gh auth login"
            if code == NOT_LOGGED_IN
            else f"gh {' '.join(args[:2])} exited {code}: {output.strip()[:300]}"
        )
        self.code = code
        self.output = output


async def gh(machine: prakta_sdk.Machine, args: Sequence[str], cwd: str | None = None) -> str:
    """Run ``gh <args>`` on ``machine`` and return its output; raises
    :class:`GhError` when it fails."""
    process = await machine.spawn(["gh", *args], cwd=cwd, env=dict(GH_ENV), stdin=False)
    lines = [line.text async for line in process.lines()]
    code = await process.wait()
    output = "\n".join(lines)
    if code != 0:
        raise GhError(args, code, output)
    return output


async def check(ctx: prakta_sdk.PluginContext) -> prakta_sdk.Check:
    """Whether ``gh`` on the main machine is signed in, and as whom."""
    if ctx.machine is None:
        return prakta_sdk.Check(False, "主机器离线")
    argv = ["gh", "api", "user", "--jq", ".login"]
    try:
        async with asyncio.timeout(CHECK_SECONDS):
            asked = await prakta_sdk.capture(ctx.machine, argv, env=dict(GH_ENV))
    except TimeoutError:
        return prakta_sdk.Check(False, "GitHub 没有响应：检查这台机器的网络")
    if asked.code == 0 and asked.stdout.strip():
        return prakta_sdk.Check(True, "使用这台机器上 gh 的登录", asked.stdout.strip())
    if asked.code == 127:
        return prakta_sdk.Check(False, "没有找到 gh 命令：安装 GitHub CLI 后运行 gh auth login")
    if asked.code == NOT_LOGGED_IN:
        return prakta_sdk.Check(False, str(GhError(argv, asked.code, "")))
    if "401" in asked.stderr + asked.stdout:
        return prakta_sdk.Check(False, "gh 的登录已失效：重新运行 gh auth login")
    return prakta_sdk.Check(False, "gh 访问 GitHub 失败：运行 gh auth status 查看原因")


def parse_json(output: str) -> Any:
    """The JSON gh printed, skipping any warning lines before it (the
    machine's output stream may carry stderr lines too)."""
    try:
        return json.loads(output)
    except ValueError:
        lines = output.splitlines()
        for i, line in enumerate(lines):
            if line.lstrip().startswith(("[", "{")):
                try:
                    return json.loads("\n".join(lines[i:]))
                except ValueError:
                    continue
        raise


def checks_summary(rollup: Any) -> str:
    """One phrase for a PR's ``statusCheckRollup``: failing, running or
    passed; empty when it has no checks."""
    states = [check_state(item) for item in rollup or [] if isinstance(item, dict)]
    if not states:
        return ""
    if "failed" in states:
        return "检查未通过"
    if "running" in states:
        return "检查运行中"
    return "检查通过"


def check_state(item: dict[str, Any]) -> str:
    """``passed``, ``failed`` or ``running`` for one check run or status."""
    if item.get("__typename") == "StatusContext" or "state" in item:
        state = str(item.get("state") or "").upper()
        if state == "SUCCESS":
            return "passed"
        return "running" if state in ("PENDING", "EXPECTED") else "failed"
    if str(item.get("status") or "").upper() != "COMPLETED":
        return "running"
    conclusion = str(item.get("conclusion") or "").upper()
    return "passed" if conclusion in ("SUCCESS", "NEUTRAL", "SKIPPED") else "failed"
