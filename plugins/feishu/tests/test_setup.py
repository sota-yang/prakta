"""Connecting the Feishu plugin: its check, and the command that creates the app."""

from __future__ import annotations

from typing import Any

import pytest

from prakta_plugin_feishu import check
from prakta_plugin_feishu.api import FeishuError
from prakta_plugin_feishu.create_app import ALL_MESSAGES_SCOPE, create

KEYS = {"FEISHU_APP_ID": "cli_test", "FEISHU_APP_SECRET": "s3cret"}
OWNER = {"owner_id": "ou_owner"}


class Platform:
    """Answers the one call the check makes."""

    def __init__(self, answer: dict[str, Any] | Exception) -> None:
        self.answer = answer

    async def request(self, method: str, path: str, **_: Any) -> dict[str, Any]:
        assert (method, path) == ("GET", "/open-apis/bot/v3/info")
        if isinstance(self.answer, Exception):
            raise self.answer
        return {"code": 0, "bot": self.answer}


async def test_check_names_the_bot(plugin_context: Any) -> None:
    bot = Platform({"app_name": "Prakta", "activate_status": 2})
    done = await check(plugin_context(OWNER, **KEYS), api=bot)
    assert (done.ok, done.account) == (True, "Prakta")
    no_owner = await check(plugin_context(**KEYS), api=bot)
    assert not no_owner.ok and "open_id" in no_owner.text
    draft = Platform({"app_name": "Prakta", "activate_status": 3})
    unpublished = await check(plugin_context(OWNER, **KEYS), api=draft)
    assert not unpublished.ok and "发布版本" in unpublished.text


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (FeishuError(10014, "app secret invalid"), "App ID 或 App Secret 不正确"),
        (FeishuError(11205, "app do not have bot"), "没有机器人能力"),
        (FeishuError(99, "s3cret"), "返回错误 99"),
        (ConnectionError("s3cret"), "无法连接"),
        (TimeoutError(), "没有响应"),
    ],
)
async def test_check_says_what_is_in_the_way(
    plugin_context: Any, failure: Exception, text: str
) -> None:
    result = await check(plugin_context(OWNER, **KEYS), api=Platform(failure))
    assert not result.ok and text in result.text and "s3cret" not in result.text


async def test_check_with_nothing_filled_in(plugin_context: Any) -> None:
    result = await check(plugin_context())
    assert not result.ok and "未填写" in result.text


class Registration:
    def __init__(self, answer: dict[str, Any] | Exception) -> None:
        self.answer = answer
        self.asked: dict[str, Any] = {}

    async def __call__(self, *, on_qr_code: Any, **asked: Any) -> dict[str, Any]:
        self.asked = asked
        on_qr_code({"url": "https://open.feishu.cn/page/x", "expire_in": 600})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Prakta:
    """The ``prakta`` command: what it was called with, and on its input."""

    def __init__(self, code: int = 0) -> None:
        self.code = code
        self.calls: list[tuple[list[str], str]] = []

    async def __call__(self, argv: list[str], stdin: str) -> tuple[int, str]:
        self.calls.append((argv, stdin))
        return self.code, ""


APP = {
    "client_id": "cli_new",
    "client_secret": "s3cret",
    "user_info": {"open_id": "ou_me", "tenant_brand": "lark"},
}


async def test_a_confirmed_app_is_saved_into_the_plugin(capsys: Any) -> None:
    prakta, registration = Prakta(), Registration(APP)
    code = await create(name="Prakta", register=registration, run=prakta, cli="/bin/prakta")
    assert code == 0
    command = ["/bin/prakta", "plugin", "update", "feishu"]
    assert prakta.calls == [
        ([*command, "domain=lark", "owner_id=ou_me"], ""),
        ([*command, "--secret", "FEISHU_APP_ID"], "cli_new"),
        ([*command, "--secret", "FEISHU_APP_SECRET"], "s3cret"),
    ]
    said = capsys.readouterr().out
    assert said.startswith("https://open.feishu.cn/page/x\n") and "s3cret" not in said
    asked = registration.asked["addons"]
    assert asked["events"] == {"items": {"tenant": ["im.message.receive_v1"]}}
    assert ALL_MESSAGES_SCOPE not in asked["scopes"]["tenant"]

    await create(name="P", all_messages=True, register=registration, run=prakta)
    assert ALL_MESSAGES_SCOPE in registration.asked["addons"]["scopes"]["tenant"]


async def test_an_app_that_was_not_confirmed_or_not_saved(capsys: Any) -> None:
    prakta = Prakta()
    refused = Registration(RuntimeError("access_denied"))
    assert await create(name="P", register=refused, run=prakta) == 1
    assert not prakta.calls and "access_denied" in capsys.readouterr().out

    assert await create(name="P", register=Registration(APP), run=Prakta(code=2)) == 1
    said = capsys.readouterr().out
    assert "https://open.larksuite.com/app/cli_new/baseinfo" in said and "s3cret" not in said
