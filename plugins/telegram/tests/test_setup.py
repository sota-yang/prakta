"""Connecting the Telegram plugin: its check."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import prakta_sdk
from prakta_plugin_telegram import check
from prakta_plugin_telegram.bot_api import TelegramError

OWNER = {"owner_user_id": "1001"}
ME = {"username": "prakta_bot", "can_read_all_group_messages": True}


class Secrets:
    def __init__(self, token: str) -> None:
        self.token = token

    async def get(self, key: str) -> str:
        return self.token

    async def require(self, key: str) -> str:
        return self.token


class Telegram:
    def __init__(self, me: dict[str, Any] | Exception, webhook: str = "") -> None:
        self.answers = {"getMe": me, "getWebhookInfo": {"url": webhook}}

    async def call(self, method: str, params: dict[str, Any], *, timeout: float | None = None):
        answer = self.answers[method]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def aclose(self) -> None:
        raise AssertionError("a given client is not closed")


def context(settings: dict[str, Any], token: str = "123:s3cret") -> prakta_sdk.PluginContext:
    return prakta_sdk.PluginContext(name="telegram", settings=settings, secrets=Secrets(token))


async def test_check_names_the_bot() -> None:
    done = await check(context(OWNER), api=Telegram(ME))
    assert (done.ok, done.text, done.account) == (True, "机器人可用", "@prakta_bot")
    private = await check(context(OWNER), api=Telegram({"username": "prakta_bot"}))
    assert private.ok and "隐私模式" in private.text
    no_owner = await check(context({}), api=Telegram(ME))
    assert not no_owner.ok and "用户 ID" in no_owner.text


@pytest.mark.parametrize(
    ("api", "text"),
    [
        (Telegram(TelegramError(401, "Unauthorized")), "Bot Token 不正确"),
        (Telegram(TelegramError(502, "s3cret")), "返回错误 502"),
        (Telegram(httpx.ConnectError("s3cret")), "无法连接"),
        (Telegram(TimeoutError()), "无法连接"),
        (Telegram(ME, webhook="https://elsewhere"), "Webhook"),
    ],
)
async def test_check_says_what_is_in_the_way(api: Telegram, text: str) -> None:
    result = await check(context(OWNER), api=api)
    assert not result.ok and text in result.text and "s3cret" not in result.text


async def test_check_with_nothing_filled_in() -> None:
    result = await check(context({}, token=""))
    assert result == prakta_sdk.Check(False, "未填写 Bot Token")
