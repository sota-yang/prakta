# ruff: noqa: RUF001
"""Whether the Bot Token works."""

from __future__ import annotations

import asyncio

import httpx

import prakta_sdk

from .bot_api import BotApi, HttpBotApi, TelegramError

SECONDS = 10.0


async def check(ctx: prakta_sdk.PluginContext, *, api: BotApi | None = None) -> prakta_sdk.Check:
    """Asks Telegram whose token it is, and whether its messages can reach
    Prakta."""
    token = (await ctx.secret("TELEGRAM_BOT_TOKEN")).strip()
    if not token:
        return prakta_sdk.Check(False, "未填写 Bot Token")
    client = api or HttpBotApi(token)
    try:
        async with asyncio.timeout(SECONDS):
            me = await client.call("getMe", {})
            webhook = (await client.call("getWebhookInfo", {})).get("url")
    except TelegramError as exc:
        if exc.code in (401, 404):
            return prakta_sdk.Check(False, "Bot Token 不正确：在 @BotFather 重新获取")
        return prakta_sdk.Check(False, f"Telegram 返回错误 {exc.code}")
    except (TimeoutError, httpx.HTTPError):
        return prakta_sdk.Check(False, "无法连接 api.telegram.org：检查网络或代理")
    finally:
        if api is None:
            await client.aclose()
    name = f"@{me['username']}" if me.get("username") else str(me.get("first_name") or "")
    if webhook:
        return prakta_sdk.Check(False, "这个机器人设置了 Webhook：删除后才能接收消息", name)
    if not str(ctx.settings.get("owner_user_id") or "").strip():
        return prakta_sdk.Check(False, "未填写你的 Telegram 用户 ID", name)
    if not me.get("can_read_all_group_messages"):
        return prakta_sdk.Check(True, "机器人可用；隐私模式已开启，群里只能收到 @ 它的消息", name)
    return prakta_sdk.Check(True, "机器人可用", name)
