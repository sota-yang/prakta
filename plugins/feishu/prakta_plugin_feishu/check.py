# ruff: noqa: RUF001
"""Whether the app the plugin is given works as a bot."""

from __future__ import annotations

import asyncio

import prakta_sdk

from .api import FeishuApi, LarkApi

SECONDS = 10.0
#: What the platform answers for credentials it does not know, and for an app
#: without the bot ability.
WRONG_CREDENTIALS = frozenset({10003, 10014})
NOT_A_BOT = 11205
#: ``activate_status`` of an app nobody can write to yet, or any more.
INACTIVE = frozenset({0, 1, 3, 5, 6})


async def check(ctx: prakta_sdk.PluginContext, *, api: FeishuApi | None = None) -> prakta_sdk.Check:
    """Asks the platform which bot the App ID and App Secret belong to."""
    app_id, app_secret = [
        (await ctx.secret(key)).strip() for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET")
    ]
    if not (app_id and app_secret):
        return prakta_sdk.Check(False, "未填写 App ID 和 App Secret")
    api = api or LarkApi(app_id, app_secret, domain=str(ctx.settings.get("domain") or "feishu"))
    try:
        async with asyncio.timeout(SECONDS):
            info = await api.request("GET", "/open-apis/bot/v3/info")
    except TimeoutError:
        return prakta_sdk.Check(False, "飞书开放平台没有响应：检查网络")
    except Exception as exc:  # noqa: BLE001 - lark-oapi raises its own and requests' errors
        return prakta_sdk.Check(False, _why(getattr(exc, "code", None)))
    bot = info.get("bot") or {}
    name = str(bot.get("app_name") or "")
    if bot.get("activate_status") in INACTIVE:
        return prakta_sdk.Check(False, "应用没有启用：在开发者后台发布版本并通过审核", name)
    if not str(ctx.settings.get("owner_id") or "").strip():
        return prakta_sdk.Check(False, "未填写你的 open_id", name)
    return prakta_sdk.Check(True, "机器人可用", name)


def _why(code: object) -> str:
    if code in WRONG_CREDENTIALS:
        return "App ID 或 App Secret 不正确，或者平台选错了"
    if code == NOT_A_BOT:
        return "应用没有机器人能力：在开发者后台添加机器人并发布版本"
    if isinstance(code, int):
        return f"飞书开放平台返回错误 {code}"
    return "无法连接飞书开放平台：检查网络和平台设置"
