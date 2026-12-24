"""Signing in to the bot and to the owner's account, and how each stands."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, cast

import pytest

import prakta_sdk
from prakta_plugin_feishu import FeishuOwnChannel, bot_check, bot_sign_in, me_check, me_sign_in
from prakta_plugin_feishu.api import FeishuError
from prakta_plugin_feishu.lark_cli import follow_command, run_command
from prakta_plugin_feishu.scopes import ALL_MESSAGES, NEEDS
from prakta_sdk import Check

KEYS = {"FEISHU_APP_ID": "cli_test", "FEISHU_APP_SECRET": "s3cret"}
OWNER = {"owner_id": "ou_owner"}
BOT_INFO = "/open-apis/bot/v3/info"
SCOPES = "/open-apis/application/v6/scopes"
ALL = [need.scope for need in NEEDS]


class Links(list[tuple[str, str, float]]):
    """What was shown to the owner."""

    def __call__(self, url: str, *, text: str = "", seconds: float = 600) -> None:
        self.append((url, text, seconds))


class Platform:
    """Answers what the bot's check asks."""

    def __init__(self, bot: dict[str, Any] | Exception, scopes: Any = ALL) -> None:
        self.bot = bot
        self.scopes = scopes

    async def request(self, method: str, path: str, **_: Any) -> dict[str, Any]:
        assert method == "GET"
        answer = self.bot if path == BOT_INFO else self.scopes
        if isinstance(answer, Exception):
            raise answer
        if path == BOT_INFO:
            return {"code": 0, "bot": answer}
        assert path == SCOPES
        granted = [{"scope_name": s, "scope_type": "tenant", "grant_status": 1} for s in answer]
        pending = {"scope_name": ALL_MESSAGES.scope, "scope_type": "tenant", "grant_status": 2}
        as_user = {"scope_name": ALL[0], "scope_type": "user", "grant_status": 1}
        return {"code": 0, "data": {"scopes": [*granted, pending, as_user]}}

    async def download(self, path: str, *, query: dict[str, str]) -> bytes:
        raise AssertionError


GOOD = {"app_name": "Prakta", "activate_status": 2}


# -- the bot -----------------------------------------------------------------


async def test_a_bot_that_works_and_what_it_lacks(plugin_context: Any) -> None:
    async def check(settings: dict[str, Any], *scopes: str | Exception) -> Any:
        given = scopes[0] if scopes and isinstance(scopes[0], Exception) else scopes or ALL
        return await bot_check(plugin_context(settings, **KEYS), api=Platform(GOOD, given))

    works = await check(OWNER)
    assert (works.ok, works.account, works.text, works.incomplete) == (True, "Prakta", "", False)
    # The broad scope of an app that was there before does as well.
    broad = await check(OWNER, ALL[0], ALL[1], "im:message", "im:chat", ALL[5])
    assert not broad.incomplete

    less = await check(OWNER, *ALL[1:])
    assert less.ok and less.incomplete and less.text == "缺少权限：接收私聊消息"  # noqa: RUF001
    waits = await check({**OWNER, "all_messages": True})
    assert waits.incomplete and "接收群里的所有消息" in waits.text
    assert (await check({})).incomplete
    # An app that may not list its scopes is not called wrong for it.
    assert not (await check(OWNER, FeishuError(99991672, "no permission"))).incomplete


async def test_a_bot_that_is_not_there_or_not_active(plugin_context: Any) -> None:
    assert await bot_check(plugin_context()) == Check(False)
    draft = Platform({"app_name": "Prakta", "activate_status": 3})
    result = await bot_check(plugin_context(OWNER, **KEYS), api=draft)
    assert not result.ok and "尚未启用" in result.text


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (FeishuError(10014, "app secret invalid"), "凭证不正确"),
        (FeishuError(11205, "app do not have bot"), "没有机器人能力"),
        (FeishuError(99, "s3cret"), "返回错误 99"),
        (ConnectionError("s3cret"), "无法连接"),
        (TimeoutError(), "没有响应"),
    ],
)
async def test_the_check_says_what_is_in_the_way(
    plugin_context: Any, failure: Exception, text: str
) -> None:
    result = await bot_check(plugin_context(OWNER, **KEYS), api=Platform(failure))
    assert not result.ok and text in result.text and "s3cret" not in result.text


class Registration:
    def __init__(self, answer: dict[str, Any] | Exception) -> None:
        self.answer = answer
        self.asked: dict[str, Any] = {}

    async def __call__(self, *, on_qr_code: Any, **asked: Any) -> dict[str, Any]:
        self.asked = asked
        on_qr_code({"url": "https://open.feishu.cn/page/x", "expire_in": 300})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


APP = {
    "client_id": "cli_new",
    "client_secret": "s3cret",
    "user_info": {"open_id": "ou_me", "tenant_brand": "lark"},
}


async def test_a_bot_is_created_and_later_given_what_it_lacks(plugin_context: Any) -> None:
    links, registration = Links(), Registration(APP)
    made = await bot_sign_in(plugin_context(), links, register=registration)
    assert links[0][0] == "https://open.feishu.cn/page/x" and links[0][2] == 300
    assert made.settings == {"domain": "lark", "owner_id": "ou_me"}
    assert made.secrets == {"FEISHU_APP_ID": "cli_new", "FEISHU_APP_SECRET": "s3cret"}
    asked = registration.asked
    assert asked["app_id"] is None and asked["app_preset"]["name"] == "Prakta"
    assert asked["addons"]["scopes"] == {"tenant": ALL}
    assert asked["addons"]["events"] == {"items": {"tenant": ["im.message.receive_v1"]}}

    await bot_sign_in(plugin_context({"all_messages": True}, **KEYS), links, register=registration)
    asked = registration.asked
    assert asked["app_id"] == "cli_test" and asked["app_preset"] is None
    assert asked["addons"]["scopes"] == {"tenant": [*ALL, ALL_MESSAGES.scope]}


@pytest.mark.filterwarnings("ignore::DeprecationWarning")  # raised inside lark-oapi's import
async def test_lark_oapi_takes_what_the_app_is_asked_for(plugin_context: Any) -> None:
    from lark_oapi.scene.registration import _encode_addons
    from lark_oapi.scene.registration.errors import AppAccessDeniedError

    refused = Registration(AppAccessDeniedError("access_denied", ""))
    with pytest.raises(RuntimeError, match="已在飞书中取消"):
        await bot_sign_in(plugin_context(), Links(), register=refused)
    assert _encode_addons(refused.asked["addons"])


# -- the owner's account -----------------------------------------------------

#: Behaves as lark-cli does; what it knows is a JSON file beside it.
LARK_CLI = """\
#!{python}
import json, pathlib, sys

place = pathlib.Path({state!r})
state = json.loads(place.read_text())
argv = sys.argv[1:]
state["calls"].append(argv)
profile = argv[argv.index("--profile") + 1] if "--profile" in argv else ""
code, out = 0, {{}}
if argv[:2] == ["profile", "list"]:
    out = state["profiles"]
elif argv[:2] == ["profile", "use"]:
    pass
elif argv[:2] == ["config", "init"]:
    print("打开以下链接配置应用:\\n\\n  https://open.feishu.cn/page/cli?user_code=A\\n", file=sys.stderr)
    code = state["refuse_app"]
    if not code:
        state["profiles"].append({{"name": argv[argv.index("--name") + 1], "active": False}})
elif "--no-wait" in argv:
    out = {{"device_code": "dev-1", "verification_url": "https://accounts.feishu.cn/x", "expires_in": 240}}
elif "--device-code" in argv:
    code = state["refuse_login"]
    if code:
        print(json.dumps({{"ok": False, "error": {{"message": "authorization denied"}}}}), file=sys.stderr)
    else:
        state["signed_in"] = profile
elif "status" in argv:
    out = {{"identities": {{"user": {{"scope": state["scope"]}}}}}}
elif state["signed_in"] != profile:
    print(json.dumps({{"ok": False, "error": state["why_not"]}}), file=sys.stderr)
    code = 1
elif "/open-apis/authen/v1/user_info" in argv:
    out = {{"ok": True, "data": {{"name": "Ada", "open_id": "ou_ada"}}}}
elif state["no_chats"]:
    code = 1
    print(json.dumps({{"ok": False, "error": {{"code": 99991679, "message": "scope"}}}}), file=sys.stderr)
else:
    out = {{"ok": True, "data": {{"items": []}}}}
place.write_text(json.dumps(state))
if out:
    print(json.dumps(out))
sys.exit(code)
"""  # noqa: E501


class LarkCli:
    def __init__(self, folder: Path) -> None:
        self.command, self._state = folder / "lark-cli", folder / "state.json"
        self.command.write_text(LARK_CLI.format(python=sys.executable, state=str(self._state)))
        self.command.chmod(0o755)
        self.set(
            profiles=[],
            signed_in=None,
            scope="",
            no_chats=False,
            refuse_app=0,
            refuse_login=0,
            why_not={"type": "authentication", "subtype": "token_missing", "message": "log in"},
            calls=[],
        )

    def set(self, **values: Any) -> None:
        state = json.loads(self._state.read_text()) if self._state.exists() else {}
        self._state.write_text(json.dumps({**state, **values}))

    def calls(self) -> list[str]:
        return [" ".join(argv) for argv in json.loads(self._state.read_text())["calls"]]


@pytest.fixture
def lark_cli(tmp_path: Path) -> LarkCli:
    return LarkCli(tmp_path)


async def test_who_has_nothing_yet_confirms_an_app_and_signs_in(
    lark_cli: LarkCli, plugin_context: Any
) -> None:
    ctx, links = plugin_context({"lark_cli": str(lark_cli.command)}), Links()
    lark_cli.set(profiles=[{"name": "prakta-feishu", "active": True}])
    assert not (await me_check(ctx)).ok
    assert (await me_sign_in(ctx, links)).secrets == {}
    app, login = links
    assert app[0] == "https://open.feishu.cn/page/cli?user_code=A" and "第 1 步" in app[1]
    assert login[0] == "https://accounts.feishu.cn/x" and "第 2 步" in login[1]
    assert login[2] == 240
    calls = lark_cli.calls()
    assert "config init --new --name prakta-user" in calls and "profile use prakta-user" in calls
    assert calls[-1] == "--profile prakta-user auth login --device-code dev-1 --json"
    works = await me_check(ctx)
    assert (works.ok, works.account, works.incomplete) == (True, "Ada", False)


async def test_a_login_of_the_owners_own_is_used(lark_cli: LarkCli, plugin_context: Any) -> None:
    lark_cli.set(
        profiles=[{"name": "other"}, {"name": "work", "active": True}, {"name": "prakta-feishu"}],
        signed_in="work",
    )
    ctx, links = plugin_context({"lark_cli": str(lark_cli.command)}), Links()
    assert (await me_check(ctx)).account == "Ada"
    chosen = plugin_context({"lark_cli": str(lark_cli.command), "lark_cli_profile": "other"})
    assert await me_check(chosen) == Check(False)
    lark_cli.set(why_not={"code": 99991677, "message": "expired"})
    assert "过期" in (await me_check(chosen)).text
    lark_cli.set(why_not={"type": "network", "message": "no route"})
    assert "无法连接" in (await me_check(chosen)).text

    lark_cli.set(no_chats=True)
    narrow = await me_check(ctx)
    assert narrow.ok and narrow.incomplete and "读取消息" in narrow.text
    lark_cli.set(no_chats=False)

    own = plugin_context({"lark_cli": str(lark_cli.command), "own_channel": True})
    silent = await me_check(own)
    assert silent.incomplete and "以你的身份发送消息" in silent.text
    lark_cli.set(scope="im:message im:message.send_as_user")
    assert not (await me_check(own)).incomplete

    await me_sign_in(ctx, links)
    [link] = links
    assert "步" not in link[1]
    [begun] = [c for c in lark_cli.calls() if "--no-wait" in c]
    assert begun.startswith("--profile work auth login --domain im,contact,docs,")
    assert "--scope" not in begun
    await me_sign_in(own, links)
    assert "--scope im:message.send_as_user" in lark_cli.calls()[-2]


async def test_what_keeps_the_owner_from_signing_in(
    lark_cli: LarkCli, plugin_context: Any, tmp_path: Path
) -> None:
    ctx = plugin_context({"lark_cli": str(lark_cli.command)})
    lark_cli.set(refuse_app=1, profiles={"ok": False, "error": {"message": "no config"}})
    with pytest.raises(RuntimeError, match="未能创建用于登录的应用"):
        await me_sign_in(ctx, Links())
    lark_cli.set(profiles=[{"name": "work", "active": True}], refuse_login=1)
    with pytest.raises(RuntimeError, match="authorization denied"):
        await me_sign_in(ctx, Links())
    missing = plugin_context({"lark_cli": str(tmp_path / "nothing")})
    for asked in (me_check(missing), me_sign_in(missing, Links())):
        with pytest.raises(RuntimeError, match="没有安装飞书的命令行工具"):
            await asked


async def test_giving_up_ends_the_program_behind_a_wrapper(tmp_path: Path) -> None:
    pid = tmp_path / "pid"
    real = f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    start = f"import subprocess; subprocess.run([{sys.executable!r}, '-c', {real!r}])"
    wrapper = [sys.executable, "-c", start]
    for run in (run_command(wrapper, ""), follow_command(wrapper, lambda _line: None)):
        running = asyncio.create_task(cast(Any, run))
        async with asyncio.timeout(10):
            while not (pid.exists() and pid.read_text()):
                await asyncio.sleep(0.02)
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        async with asyncio.timeout(5):
            while _runs(int(pid.read_text())):
                await asyncio.sleep(0.02)
        pid.unlink()


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def test_ai_in_chats_works_as_the_owner_and_never_as_the_bot(
    lark_cli: LarkCli, tmp_path: Path
) -> None:
    class Host:
        async def settings(self, _channel: str) -> dict[str, Any]:
            return {"lark_cli": str(lark_cli.command)}

    lark_cli.set(
        profiles=[{"name": "prakta-feishu", "active": True}, {"name": "work"}], signed_in="work"
    )
    prakta_sdk.set_host(cast(Any, Host()))
    stop = asyncio.Event()
    kept = tmp_path / "channel"
    running = asyncio.create_task(FeishuOwnChannel(data_dir=kept).run(stop))
    try:
        async with asyncio.timeout(10):
            while not (kept / "state.json").exists():
                await asyncio.sleep(0.05)
    finally:
        stop.set()
        await running
        prakta_sdk.set_host(None)
    asked = [call for call in lark_cli.calls() if " api " in call]
    assert asked and all(call.startswith("--profile work api ") for call in asked)
