# ruff: noqa: RUF001
"""Whether ``lark-cli`` is signed in as the owner."""

from __future__ import annotations

import asyncio

import prakta_sdk

from .lark_cli import FeishuError, LarkCliApi, OpenApi, run_command

SECONDS = 10.0
SIGN_IN = "lark-cli auth login --domain im,contact"


async def check(ctx: prakta_sdk.PluginContext, *, api: OpenApi | None = None) -> prakta_sdk.Check:
    """Asks the platform who the login belongs to, and whether it may read
    chats."""
    command = str(ctx.settings.get("lark_cli") or "lark-cli")
    if api is None:
        code, _, _ = await run_command([command, "--version"], "")
        if code == 127:
            return prakta_sdk.Check(False, f"没有找到 {command} 命令：先安装并登录 lark-cli")
        api = LarkCliApi(command=command, profile=str(ctx.settings.get("lark_cli_profile") or ""))
    name = ""
    try:
        async with asyncio.timeout(SECONDS):
            me = await api.request("GET", "/open-apis/authen/v1/user_info")
            name = str(me.get("name") or "")
            await api.request("GET", "/open-apis/im/v1/chats", query={"page_size": 1})
    except TimeoutError:
        return prakta_sdk.Check(False, "飞书没有响应：检查网络", name)
    except FeishuError:
        if name:
            return prakta_sdk.Check(False, f"这个登录不能读取聊天：运行 {SIGN_IN}", name)
        return prakta_sdk.Check(False, f"lark-cli 没有以本人身份登录：运行 {SIGN_IN}")
    return prakta_sdk.Check(True, "使用这台机器上 lark-cli 的登录", name)
