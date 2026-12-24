# ruff: noqa: RUF001
"""prakta-feishu-app: create the bot's app, for the owner to confirm once.

Prints an address, waits until the owner confirmed there, and saves the new
app's App ID and App Secret and the owner's id under that app into the plugin
through the ``prakta`` command. The App Secret is not printed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any, cast

from .lark_cli import run_command

#: What the plugin uses; the platform's own preset for bots comes on top.
SCOPES = [
    "im:message.p2p_msg:readonly",
    "im:message.group_at_msg:readonly",
    "im:message:send_as_bot",
    "im:message:readonly",
    "im:chat:readonly",
    "contact:user.base:readonly",
]
#: Every message of a group, not only those that mention the bot. A tenant's
#: admin has to approve it.
ALL_MESSAGES_SCOPE = "im:message.group_msg"
Register = Callable[..., Awaitable[dict[str, Any]]]


async def create(
    *,
    name: str,
    all_messages: bool = False,
    register: Register | None = None,
    run: Callable[[list[str], str], Awaitable[tuple[int, str]]] = run_command,
    cli: str = "",
) -> int:
    if register is None:
        from lark_oapi import aregister_app

        register = cast(Register, aregister_app)

    def show(info: dict[str, Any]) -> None:
        minutes = int(info.get("expire_in") or 600) // 60
        print(f"{info['url']}\n等待确认，{minutes} 分钟内有效", flush=True)

    try:
        app = await register(
            on_qr_code=show,
            app_preset={"name": name},
            addons={
                "scopes": {"tenant": [*SCOPES, *([ALL_MESSAGES_SCOPE] if all_messages else [])]},
                "events": {"items": {"tenant": ["im.message.receive_v1"]}},
                "callbacks": {"items": ["card.action.trigger"]},
            },
        )
    except Exception as exc:  # noqa: BLE001 - refused, expired or no network
        print(f"没有创建应用：{exc}")
        return 1
    app_id, user = str(app["client_id"]), app.get("user_info") or {}
    domain = "lark" if user.get("tenant_brand") == "lark" else "feishu"
    command = [cli or os.environ.get("PRAKTA_CLI") or "prakta", "plugin", "update", "feishu"]
    values = [f"domain={domain}"]
    if user.get("open_id"):
        values.append(f"owner_id={user['open_id']}")
    saved = [
        await run([*command, *values], ""),
        await run([*command, "--secret", "FEISHU_APP_ID"], app_id),
        await run([*command, "--secret", "FEISHU_APP_SECRET"], str(app["client_secret"])),
    ]
    print(f"应用 {app_id} 已创建")
    if any(code != 0 for code, _ in saved):
        host = "open.larksuite.com" if domain == "lark" else "open.feishu.cn"
        print(f"保存到插件失败，请从 https://{host}/app/{app_id}/baseinfo 复制 App Secret")
        return 1
    print("App ID、App Secret 已保存到插件" + ("" if user.get("open_id") else "，还缺 owner_id"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prakta-feishu-app", description=__doc__)
    parser.add_argument("--name", default="Prakta", help="the bot's name")
    parser.add_argument(
        "--all-messages",
        action="store_true",
        help="also ask for every group message, which an admin has to approve",
    )
    args = parser.parse_args(argv)
    return asyncio.run(create(name=args.name, all_messages=args.all_messages))
