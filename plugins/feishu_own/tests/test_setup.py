"""Connecting the Feishu own-account plugin: its check."""

from __future__ import annotations

from typing import Any

import prakta_sdk
from prakta_plugin_feishu_own import check
from prakta_plugin_feishu_own.lark_cli import FeishuError


class Platform:
    def __init__(self, *refused: str) -> None:
        self.refused = refused
        self.asked: list[str] = []

    async def request(self, method: str, path: str, **_: Any) -> dict[str, Any]:
        self.asked.append(f"{method} {path}")
        if path in self.refused:
            raise FeishuError(99991679, "no permission")
        return {"name": "Owner", "open_id": "ou_owner"}


CONTEXT = prakta_sdk.PluginContext(name="feishu_own")


async def test_check_names_the_owner() -> None:
    platform = Platform()
    assert await check(CONTEXT, api=platform) == prakta_sdk.Check(
        True, "使用这台机器上 lark-cli 的登录", "Owner"
    )
    # Nothing but reading.
    assert all(call.startswith("GET ") for call in platform.asked)


async def test_check_says_how_to_sign_in() -> None:
    out = await check(CONTEXT, api=Platform("/open-apis/authen/v1/user_info"))
    assert not out.ok and "lark-cli auth login" in out.text and not out.account
    narrow = await check(CONTEXT, api=Platform("/open-apis/im/v1/chats"))
    assert not narrow.ok and "不能读取聊天" in narrow.text and narrow.account == "Owner"


async def test_check_without_lark_cli() -> None:
    settings = {"lark_cli": "/nonexistent/lark-cli"}
    context = prakta_sdk.PluginContext(name="feishu_own", settings=settings)
    missing = await check(context)
    assert not missing.ok and "没有找到 /nonexistent/lark-cli" in missing.text
