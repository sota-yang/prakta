# ruff: noqa: RUF001
"""The two accounts of the plugin: the bot, an app of its owner's own, and the
owner's Feishu account, which lark-cli keeps the login of."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, cast

from prakta_sdk import Check, PluginContext, ShowLink, SignedIn

from .api import FeishuApi, FeishuError, LarkApi
from .lark_cli import (
    BOT_PROFILE,
    NOT_FOUND,
    LarkCliApi,
    OpenApi,
    Runner,
    SignedOut,
    follow_command,
    run_command,
)
from .scopes import needs

SECONDS = 10.0

# -- the bot -----------------------------------------------------------------

#: What the platform answers for credentials it does not know, and for an app
#: without the bot ability.
WRONG_CREDENTIALS = frozenset({10003, 10014})
NOT_A_BOT = 11205
#: ``activate_status`` of an app nobody can write to yet, or any more.
INACTIVE = frozenset({0, 1, 3, 5, 6})
GRANTED = 1
Register = Callable[..., Awaitable[dict[str, Any]]]


async def bot_check(ctx: PluginContext, *, api: FeishuApi | None = None) -> Check:
    """Asks the platform which bot the credentials belong to and what it is
    allowed."""
    app_id, app_secret = await _credentials(ctx)
    if not (app_id and app_secret):
        return Check(False)
    api = api or LarkApi(app_id, app_secret, domain=str(ctx.settings.get("domain") or "feishu"))
    try:
        async with asyncio.timeout(SECONDS):
            info = await api.request("GET", "/open-apis/bot/v3/info")
            granted = await _granted(api)
    except TimeoutError:
        return Check(False, "飞书没有响应，请检查网络")
    except Exception as exc:  # noqa: BLE001 - lark-oapi raises its own and requests' errors
        return Check(False, _why(getattr(exc, "code", None)))
    bot = info.get("bot") or {}
    name = str(bot.get("app_name") or "")
    if bot.get("activate_status") in INACTIVE:
        return Check(False, "应用尚未启用，正在等待管理员审核或已被停用", name)
    lacking = [
        need.what_for
        for need in needs(all_messages=bool(ctx.settings.get("all_messages")))
        if granted is not None and not need.met(granted)
    ]
    if lacking:
        return Check(True, f"缺少权限：{'、'.join(lacking)}", name, incomplete=True)
    if not str(ctx.settings.get("owner_id") or "").strip():
        return Check(True, "无法识别哪些消息是你发的", name, incomplete=True)
    return Check(True, "", name)


async def _credentials(ctx: PluginContext) -> tuple[str, str]:
    app_id, app_secret = [
        (await ctx.secret(key)).strip() for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET")
    ]
    return app_id, app_secret


async def _granted(api: FeishuApi) -> set[str] | None:
    """The scopes the app has, or ``None`` when that cannot be found out."""
    try:
        data = (await api.request("GET", "/open-apis/application/v6/scopes")).get("data") or {}
    except FeishuError:
        return None
    return {
        str(scope.get("scope_name"))
        for scope in data.get("scopes") or ()
        if scope.get("scope_type") == "tenant" and scope.get("grant_status") == GRANTED
    }


def _why(code: object) -> str:
    if code in WRONG_CREDENTIALS:
        return "应用凭证不正确，或平台选择有误"
    if code == NOT_A_BOT:
        return "该应用没有机器人能力"
    if isinstance(code, int):
        return f"飞书返回错误 {code}"
    return "无法连接飞书，请检查网络"


async def bot_sign_in(
    ctx: PluginContext, show: ShowLink, *, register: Register | None = None
) -> SignedIn:
    """Creates the bot's app, or gives the one there is what it lacks: the page
    lists the permissions, and the owner confirms once."""
    if register is None:
        from lark_oapi import aregister_app

        register = cast(Register, aregister_app)
    app_id, _ = await _credentials(ctx)
    scopes = [need.scope for need in needs(all_messages=bool(ctx.settings.get("all_messages")))]
    addons = {
        "scopes": {"tenant": scopes},
        "events": {"items": {"tenant": ["im.message.receive_v1"]}},
        "callbacks": {"items": ["card.action.trigger"]},
    }
    told = "确认要添加的权限" if app_id else "确认机器人的名称和权限"
    try:
        app = await register(
            on_qr_code=lambda link: show(
                link["url"], text=told, seconds=float(link.get("expire_in") or 600)
            ),
            app_preset=None if app_id else {"name": "Prakta"},
            addons=addons,
            app_id=app_id or None,
        )
    except Exception as exc:
        raise RuntimeError(_refused(exc)) from exc
    user = app.get("user_info") or {}
    settings = {"domain": "lark" if user.get("tenant_brand") == "lark" else "feishu"}
    if user.get("open_id"):
        settings["owner_id"] = str(user["open_id"])
    return SignedIn(
        settings=settings,
        secrets={
            "FEISHU_APP_ID": str(app["client_id"]),
            "FEISHU_APP_SECRET": str(app["client_secret"]),
        },
    )


def _refused(exc: Exception) -> str:
    code = getattr(exc, "code", "")
    if code == "access_denied":
        return "已在飞书中取消"
    if code == "expired_token":
        return "链接已过期，请重试"
    return f"未能创建应用：{exc}"


# -- the owner's account -----------------------------------------------------

#: What the Bots help with; the owner sees the list and may take from it.
DOMAINS = "im,contact,docs,drive,wiki,sheets,base,slides,calendar,task,minutes,vc,mail"
SEND_AS_OWNER = "im:message.send_as_user"
#: The lark-cli profile made when the owner has none of their own.
OWN_PROFILE = "prakta-user"
MISSING = "这台机器上没有安装飞书的命令行工具 {command}，可以让主 Bot 安装"
_LINK = re.compile(r"https://\S+")


async def me_check(
    ctx: PluginContext, *, api: OpenApi | None = None, run: Runner = run_command
) -> Check:
    """Asks the platform who lark-cli is signed in as, and whether they let it
    read their chats."""
    command = _command(ctx)
    if api is None:
        profile = await _own_profile(ctx, run)
        if profile is None:
            return Check(False)
        api = LarkCliApi(command=command, profile=profile, run=run)
    name = ""
    try:
        async with asyncio.timeout(SECONDS):
            me = await api.request("GET", "/open-apis/authen/v1/user_info")
            name = str(me.get("name") or "")
            await api.request("GET", "/open-apis/im/v1/chats", query={"page_size": 1})
            lacks = ctx.settings.get("own_channel") and SEND_AS_OWNER not in await _scopes(ctx, run)
    except TimeoutError:
        return Check(False, "飞书没有响应，请检查网络", name)
    except SignedOut as exc:
        return Check(False, "登录已过期" if exc.expired else "")
    except FeishuError:
        if name:
            return Check(True, "缺少权限：读取消息", name, incomplete=True)
        return Check(False, "无法连接飞书，请检查网络")
    if lacks:
        return Check(True, "缺少权限：以你的身份发送消息", name, incomplete=True)
    return Check(True, "", name)


async def me_sign_in(ctx: PluginContext, show: ShowLink, *, run: Runner = run_command) -> SignedIn:
    """Signs lark-cli in as the owner. It needs an app to do that with; who has
    none confirms one first."""
    command = _command(ctx)
    profile, step = await _own_profile(ctx, run), ""
    if profile is None:
        await _make_profile(command, show, run)
        profile, step = OWN_PROFILE, "第 2 步，共 2 步："
    base = [command, "--profile", profile, "auth", "login"]
    asked = ["--domain", DOMAINS]
    if ctx.settings.get("own_channel"):
        asked += ["--scope", SEND_AS_OWNER]
    code, out, err = await run([*base, *asked, "--no-wait", "--json"], "")
    link = _json(out)
    if code or not link.get("verification_url"):
        raise RuntimeError(f"未能开始登录：{_said(out, err)}")
    show(
        str(link["verification_url"]),
        text=f"{step}登录并允许 Bot 使用你的飞书",
        seconds=float(link.get("expires_in") or 600),
    )
    code, out, err = await run([*base, "--device-code", str(link["device_code"]), "--json"], "")
    if code:
        raise RuntimeError(f"未完成登录：{_said(out, err)}")
    return SignedIn()


def _command(ctx: PluginContext) -> str:
    return str(ctx.settings.get("lark_cli") or "lark-cli")


async def _own_profile(ctx: PluginContext, run: Runner) -> str | None:
    """The lark-cli profile of the owner: the one set, else the active one that
    is not the bot's; ``None`` when there is none."""
    if chosen := str(ctx.settings.get("lark_cli_profile") or ""):
        return chosen
    command = _command(ctx)
    code, out, _ = await run([command, "profile", "list"], "")
    if code == NOT_FOUND:
        raise RuntimeError(MISSING.format(command=command))
    try:
        listed = json.loads(out)
    except ValueError:
        return None
    names = [
        str(p.get("name"))
        for p in sorted(listed, key=lambda p: not p.get("active"))
        if p.get("name") != BOT_PROFILE
    ]
    return names[0] if names else None


async def _make_profile(command: str, show: ShowLink, run: Runner) -> None:
    def on_line(line: str) -> None:
        if found := _LINK.search(line):
            show(found[0], text="第 1 步，共 2 步：创建用于登录的应用", seconds=600)

    code, said = await follow_command(
        [command, "config", "init", "--new", "--name", OWN_PROFILE], on_line
    )
    if code:
        raise RuntimeError(f"未能创建用于登录的应用：{_said(said)}")
    # Commands without --profile mean the owner, whichever was made first.
    await run([command, "profile", "use", OWN_PROFILE], "")


async def _scopes(ctx: PluginContext, run: Runner) -> set[str]:
    profile = await _own_profile(ctx, run) or ""
    _, out, _ = await run([_command(ctx), "--profile", profile, "auth", "status", "--json"], "")
    user = (_json(out).get("identities") or {}).get("user") or {}
    return set(str(user.get("scope") or "").split())


def _json(text: str) -> dict[str, Any]:
    try:
        body = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    data = body.get("data")
    return data if isinstance(data, dict) else body


def _said(*texts: str) -> str:
    """The message of lark-cli's error, else the last thing it printed."""
    for text in texts:
        error = _json(text).get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    lines = [line for text in texts for line in text.splitlines() if line.strip()]
    return lines[-1].strip()[:200] if lines else "没有输出"
