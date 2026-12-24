# ruff: noqa: RUF001
"""Whether a plugin works is found out while it is still off; one that does is
turned on, and one a login on this machine is enough for is found."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from prakta.db import Database
from prakta.plugins import Plugins
from prakta_sdk import ConnectedModel

CHECKED = """\
import asyncio

import prakta_sdk


async def check(ctx):
    token = await ctx.secret("TOKEN")
    if token == "good":
        return prakta_sdk.Check(ok=True, text="signed in", account="ada")
    if token == "bad":
        raise RuntimeError(f"refused {token}")
    if ctx.settings["mode"] == "slow":
        await asyncio.sleep(60)
    if ctx.settings["mode"] == "none":
        return prakta_sdk.Check(ok=False, text="nobody is signed in")
    return prakta_sdk.Check(ok=True, account=ctx.settings["mode"])
"""

ENGINE = """\
import prakta_sdk


class Engine(prakta_sdk.Worker):
    name = "engine"

    def models(self):
        return ()

    async def check(self, machine):
        there = machine == "here"
        return prakta_sdk.CheckResult(
            installed=True, logged_in=there, detail="", extra={"account": "ada"}
        )

    async def start(self, *args, **kwargs):
        raise NotImplementedError

    async def attach(self, *args, **kwargs):
        raise NotImplementedError

    async def found(self, machine):
        return []
"""

SETUP = {"check": "mailbox_check:check", "guide": "SETUP.md"}
FIELDS = [{"key": "mode", "title": "登录", "type": "string", "default": "none"}]


@pytest.fixture
async def plugins(write_plugin: Any, make_plugins: Any, data_dir: Path) -> Plugins:
    """Three plugins, all off as folders are that somebody put there."""
    root = data_dir / "plugins"
    write_plugin(
        root,
        "mailbox",
        manifest={"setup": SETUP, "settings": FIELDS, "secrets": [{"key": "TOKEN", "title": "T"}]},
        modules={"mailbox_check": CHECKED},
    )
    (root / "mailbox" / "SETUP.md").write_text("Get a token at example.com.\n")
    write_plugin(
        root,
        "engine",
        modules={"engine_worker": ENGINE},
        brings={"workers": ["engine_worker:Engine"]},
    )
    write_plugin(
        root, "plain", manifest={"secrets": [{"key": "KEY", "title": "密钥", "required": True}]}
    )
    made: Plugins = make_plugins()
    await made.grants.load()
    await made.sync_installs()
    return made


async def test_a_plugin_is_turned_on_once_it_works(plugins: Plugins) -> None:
    refused = await plugins.connect("mailbox")
    assert (refused["ok"], refused["text"]) == (False, "nobody is signed in")
    assert refused["plugin"]["enabled"] is False
    # Looking at it left nothing of it behind.
    assert "mailbox_check" not in sys.modules

    await plugins.update_settings("mailbox", {"TOKEN": "bad"})
    assert (await plugins.connect("mailbox"))["text"] == "refused ***"

    await plugins.update_settings("mailbox", {"TOKEN": "good"})
    done = await plugins.connect("mailbox")
    assert (done["ok"], done["account"], done["plugin"]["enabled"]) == (True, "ada", True)
    # On, it is asked as it runs, and stays on when it no longer works.
    await plugins.update_settings("mailbox", {"TOKEN": ""})
    assert (await plugins.connect("mailbox"))["plugin"]["enabled"] is True


async def test_what_is_missing_is_named_before_anything_is_tried(plugins: Plugins) -> None:
    lacking = await plugins.connect("plain")
    assert (lacking["ok"], lacking["text"]) == (False, "未填写：密钥")
    assert lacking["missing"] == ["KEY"]
    await plugins.update_settings("plain", {"KEY": "x"})
    assert (await plugins.connect("plain"))["plugin"]["enabled"] is True
    with pytest.raises(KeyError):
        await plugins.connect("nothing")


async def test_what_this_machine_is_signed_in_to_is_found(
    plugins: Plugins, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await plugins.found() == []
    assert (await plugins.check("engine"))["text"] == "主机器离线"

    plugins.set_machine_provider(lambda: "here")  # type: ignore[arg-type, return-value]
    await plugins.update_settings("mailbox", {"mode": "ada@example.com"})
    # Folders somebody put there are not run without being asked for.
    assert await plugins.found() == []
    assert not {"mailbox_check", "engine_worker"} & set(sys.modules)
    async with db.transaction() as conn:
        await conn.execute("UPDATE prakta.plugin_installs SET bundled = true")
    await plugins.update_settings("mailbox", {"mode": "ada@example.com"})
    found = {f["plugin"]["id"]: f["account"] for f in await plugins.found()}
    # One that works for anybody is not something somebody is signed in to.
    assert found == {"engine": "ada", "mailbox": "ada@example.com"}
    # One that does not answer keeps nobody waiting for the others.
    monkeypatch.setattr("prakta.plugins.facade.LOOK_TIMEOUT", 0.2)
    await plugins.update_settings("mailbox", {"mode": "slow"})
    assert [f["plugin"]["id"] for f in await plugins.found()] == ["engine"]
    await plugins.update_settings("mailbox", {"mode": "ada@example.com"})
    await plugins.connect("engine")
    assert [f["plugin"]["id"] for f in await plugins.found()] == ["mailbox"]


SLOW = """\
import prakta_sdk

GO = {}


async def check(ctx):
    n = len(GO)
    GO[n] = __import__("asyncio").Event()
    await GO[n].wait()
    import slow_late

    return prakta_sdk.Check(ok=True, text=slow_late.TEXT)


async def hello(ctx, target):
    return prakta_sdk.Markdown(text="hi")
"""


async def test_checks_and_turning_on_do_not_take_the_code_from_each_other(
    write_plugin: Any, plugins: Plugins, data_dir: Path
) -> None:
    view = {"name": "hello", "title": "H", "places": ["home"], "run": "slow_check:hello"}
    write_plugin(
        data_dir / "plugins",
        "slow",
        manifest={"setup": {"check": "slow_check:check"}, "views": [view]},
        modules={"slow_check": SLOW, "slow_late": 'TEXT = "late"'},
    )
    await plugins.sync_installs()

    async def waiting() -> Any:
        async with asyncio.timeout(10):
            while not (code := sys.modules.get("slow_check")) or not code.GO:
                await asyncio.sleep(0.01)
        return code

    first, second = (asyncio.create_task(plugins.check("slow")) for _ in range(2))
    code = await waiting()
    async with asyncio.timeout(10):
        while len(code.GO) < 2:
            await asyncio.sleep(0.01)
    for n, check in enumerate((first, second)):
        code.GO[n].set()
        assert (await check)["text"] == "late"
    # What was imported on the way is gone as well.
    assert not {"slow_check", "slow_late"} & set(sys.modules)

    third = asyncio.create_task(plugins.check("slow"))
    code = await waiting()
    await plugins.enable("slow")
    code.GO[0].set()
    assert (await third)["ok"] is True
    assert sys.modules["slow_check"] is code
    await plugins.disable("slow")
    assert not {"slow_check", "slow_late"} & set(sys.modules)


ACCOUNTS = """\
import asyncio

import prakta_sdk

CONFIRMED = asyncio.Event()


async def bot_check(ctx):
    token = await ctx.secret("TOKEN")
    if not token:
        return prakta_sdk.Check(False, "没有机器人")
    lacks = token != "all"
    return prakta_sdk.Check(True, "缺少权限" if lacks else "", "robot", incomplete=lacks)


async def bot_sign_in(ctx, show):
    show("https://example.com/new", text="创建机器人", seconds=300)
    await CONFIRMED.wait()
    if ctx.settings["mode"] == "refuse":
        raise RuntimeError("用户取消了")
    return prakta_sdk.SignedIn(settings={"mode": "made"}, secrets={"TOKEN": "all"})


async def me_check(ctx):
    if ctx.settings["mode"] == "me":
        return prakta_sdk.Check(True, "", "ada")
    raise RuntimeError("没有登录")


async def me_sign_in(ctx, show):
    return None


class Post(prakta_sdk.Channel):
    name = "post"
    title = "机器人"

    async def wanted(self, ctx):
        return bool(await ctx.secret("TOKEN"))

    async def run(self, stop):
        await stop.wait()

    async def send(self, msg):
        return "1"


class Own(Post):
    name = "post_own"

    async def wanted(self, ctx):
        return ctx.settings["mode"] == "me"
"""


@pytest.fixture
async def post(write_plugin: Any, plugins: Plugins, data_dir: Path) -> Plugins:
    """A plugin with two accounts, either of which is enough."""
    write_plugin(
        data_dir / "plugins",
        "post",
        manifest={
            "settings": FIELDS,
            "secrets": [{"key": "TOKEN", "title": "T"}],
            "accounts": [
                {
                    "name": name,
                    "title": title,
                    "check": f"post_accounts:{name}_check",
                    "sign_in": f"post_accounts:{name}_sign_in",
                }
                for name, title in (("bot", "机器人"), ("me", "本人账号"))
            ],
        },
        modules={"post_accounts": ACCOUNTS},
        brings={"channels": ["post_accounts:Post", "post_accounts:Own"]},
    )
    await plugins.sync_installs()
    return plugins


async def ended(plugins: Plugins) -> dict[str, Any]:
    async with asyncio.timeout(10):
        while (found := await plugins.account("post", "bot"))["sign_in"]["state"] == "waiting":
            await asyncio.sleep(0.01)
    return found


async def test_signing_in_saves_what_it_gives_and_turns_the_plugin_on(post: Plugins) -> None:
    # Looking does not run code nobody has let run yet.
    bot, me = await post.accounts("post")
    assert (bot["ok"], bot["text"], bot["sign_in"]) == (False, "", None)
    assert (me["title"], me["ok"], me["text"]) == ("本人账号", False, "")
    assert "post_accounts" not in sys.modules
    await post.enable("post")
    bot, me = await post.accounts("post")
    assert (bot["text"], me["text"]) == ("没有机器人", "没有登录")
    await post.disable("post")
    assert (await post.connect("post"))["ok"] is False

    begun = await post.sign_in("post", "bot")
    link = begun["sign_in"]
    assert (link["state"], link["url"]) == ("waiting", "https://example.com/new")
    assert link["text"] == "创建机器人" and link["expires_at"] > 0
    # Asked for again it is the same one, and looking at the plugin meanwhile
    # leaves it its code.
    assert (await post.sign_in("post", "bot"))["sign_in"] == link
    await post.accounts("post")
    sys.modules["post_accounts"].CONFIRMED.set()

    done = await ended(post)
    assert (done["ok"], done["account"], done["incomplete"]) == (True, "robot", False)
    assert (done["sign_in"]["state"], done["sign_in"]["url"]) == ("done", None)
    assert (await post.settings("post"))["values"]["mode"] == "made"
    assert (await post.get("post"))["enabled"] is True
    # Only the account that is signed in is listened to.
    assert [c.name for c in await post.channels()] == ["post"]
    await post.update_settings("post", {"mode": "me", "TOKEN": "some"})
    assert [c.name for c in await post.channels()] == ["post", "post_own"]
    bot, me = await post.accounts("post")
    assert (bot["ok"], bot["incomplete"], bot["text"]) == (True, True, "缺少权限")
    assert (await post.check("post"))["account"] == "robot、ada"


async def test_a_channel_is_known_before_it_runs(post: Plugins, host: Any) -> None:
    seen: list[tuple[list[str], int]] = []

    async def tell() -> None:
        seen.append(([c.name for c in await post.channels()], len(host.channels)))

    await post.update_settings("post", {"TOKEN": "all"})
    post.set_channel_listener(tell)
    await post.enable("post")
    assert seen == [(["post"], 0)] and len(host.channels) == 1


async def test_a_sign_in_that_fails_says_why_and_can_be_begun_again(post: Plugins) -> None:
    await post.update_settings("post", {"mode": "refuse"})
    await post.sign_in("post", "bot")
    sys.modules["post_accounts"].CONFIRMED.set()
    failed = await ended(post)
    assert (failed["sign_in"]["state"], failed["sign_in"]["text"]) == ("failed", "用户取消了")
    assert (await post.get("post"))["enabled"] is False
    assert (await post.sign_in("post", "bot"))["sign_in"]["state"] == "waiting"
    await post.stop()

    wrong = await post.sign_in("post", "me")
    assert wrong["sign_in"]["state"] == "failed" and "not a SignedIn" in wrong["sign_in"]["text"]
    for call in (post.sign_in, post.account):
        with pytest.raises(KeyError):
            await call("post", "nobody")
    assert await post.accounts("plain") == []


async def test_a_sign_in_can_be_given_up_and_is_told_of(post: Plugins) -> None:
    told: list[str] = []

    async def tell() -> None:
        now = (await post.account("post", "bot"))["sign_in"]
        told.append(now["state"] if now else "none")

    post.on_sign_in(tell)
    await post.sign_in("post", "bot")
    assert (await post.cancel_sign_in("post", "bot"))["sign_in"] is None
    assert "post_accounts" not in sys.modules
    assert (await post.cancel_sign_in("post", "bot"))["sign_in"] is None
    async with asyncio.timeout(5):
        while told[-1:] != ["none"]:
            await asyncio.sleep(0.01)
    assert "waiting" in told

    # Neither do an address and its code outlive the version that made them.
    await post.sign_in("post", "bot")
    await post.reread("post")
    assert (await post.account("post", "bot"))["sign_in"] is None
    assert "post_accounts" not in sys.modules


async def test_turning_a_plugin_off_gives_up_its_sign_in(post: Plugins) -> None:
    await post.enable("post")
    await post.sign_in("post", "bot")
    confirmed = sys.modules["post_accounts"].CONFIRMED
    await post.disable("post")
    confirmed.set()
    await asyncio.sleep(0.05)
    assert (await post.get("post"))["enabled"] is False
    assert (await post.account("post", "bot"))["sign_in"] is None


async def test_settings_saved_at_once_are_all_there(post: Plugins) -> None:
    for i in range(10):
        await asyncio.gather(
            post.update_settings("post", {"mode": f"a{i}"}),
            post.update_settings("mailbox", {"mode": f"b{i}"}),
        )
        now = [(await post.settings(name))["values"]["mode"] for name in ("post", "mailbox")]
        assert now == [f"a{i}", f"b{i}"]


async def test_what_the_owner_confirmed_is_saved_whatever_comes(
    post: Plugins, monkeypatch: pytest.MonkeyPatch
) -> None:
    saving, go_on = asyncio.Event(), asyncio.Event()
    save = post.update_settings

    async def slow_save(name: str, values: Any) -> Any:
        saving.set()
        await go_on.wait()
        return await save(name, values)

    monkeypatch.setattr(post, "update_settings", slow_save)
    await post.sign_in("post", "bot")
    sys.modules["post_accounts"].CONFIRMED.set()
    await asyncio.wait_for(saving.wait(), 5)
    given_up = asyncio.create_task(post.cancel_sign_in("post", "bot"))
    stopped = asyncio.create_task(post.stop())
    await asyncio.sleep(0.05)
    assert not given_up.done()
    go_on.set()
    assert (await given_up)["ok"] is True
    await stopped
    assert (await post.settings("post"))["values"]["mode"] == "made"


async def test_a_check_that_is_none_keeps_the_plugin_from_loading(
    write_plugin: Any, plugins: Plugins, data_dir: Path
) -> None:
    folder = write_plugin(
        data_dir / "plugins", "wrong", manifest={"setup": {"check": "wrong_view:nothing"}}
    )
    await plugins.sync_installs()
    result = await plugins.connect("wrong")
    assert result["ok"] is False and "setup.check wrong_view:nothing" in result["text"]
    assert folder.is_dir() and result["plugin"]["enabled"] is False


async def test_the_guide_is_read_from_the_plugins_own_folder(
    write_plugin: Any, plugins: Plugins, data_dir: Path
) -> None:
    assert plugins.guide("mailbox") == "Get a token at example.com.\n"
    assert plugins.guide("plain") == plugins.guide("nothing") == ""
    (data_dir / "secret.md").write_text("no")
    write_plugin(data_dir / "plugins", "nosy", manifest={"setup": {"guide": "../../secret.md"}})
    await plugins.sync_installs()
    assert plugins.guide("nosy") == ""


async def test_a_plugin_sees_the_connected_models(plugins: Plugins) -> None:
    assert await plugins.context("plain").models() == ()
    model = ConnectedModel(id="m", name="m", api="anthropic", base_url="https://example.com")

    async def models() -> list[ConnectedModel]:
        return [model]

    plugins.set_model_list(models)
    assert await plugins.context("plain").models() == [model]


async def test_fields_to_ask_for_are_the_plugins_own(plugins: Plugins) -> None:
    assert plugins.field_keys("mailbox", ["TOKEN", "mode"]) == ["TOKEN", "mode"]
    for name, keys in (("mailbox", ["TOKENS"]), ("mailbox", []), ("nothing", ["TOKEN"])):
        with pytest.raises(ValueError, match=r"mode, TOKEN|no plugin"):
            plugins.field_keys(name, keys)
