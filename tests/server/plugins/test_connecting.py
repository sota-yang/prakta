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
    for check in (first, second):
        (await waiting()).GO[0].set()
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
