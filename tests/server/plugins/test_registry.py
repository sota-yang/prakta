"""Discovery, manifests, enable/disable, settings and secrets, and the kind
registries other blocks consume — through the ``Plugins`` facade."""

from __future__ import annotations

import json
import logging
import shutil
import sys
import textwrap
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from referencing import Registry, Resource

import prakta_sdk
from prakta.db import Database
from prakta.plugins import InvalidSettings, Plugins, manifest_problems
from tests.server.plugins.conftest import start

REPO = Path(__file__).resolve().parents[3]
EVENTS = json.loads((REPO / "schemas" / "events.schema.json").read_text())
SHAPE = jsonschema.Draft202012Validator(
    {"$ref": f"{EVENTS['$id']}#/$defs/Shape"},
    registry=Registry().with_resource(EVENTS["$id"], Resource.from_contents(EVENTS)),
)

SIDE_MODULE = """\
import prakta_sdk


async def changes(ctx, target):
    return prakta_sdk.Diff(
        base=target.base,
        head=target.branch,
        files=(prakta_sdk.DiffFile(path="a.py", additions=2, deletions=1, patch="@@"),),
    )


async def customer(ctx, target):
    return prakta_sdk.Facts(items=(prakta_sdk.Fact("chat", target.chat_id),))


async def notes(ctx, target):
    return prakta_sdk.Markdown(text=f"notes of {target.bot_id}")
"""

HOME = prakta_sdk.ViewTarget(place="home")


async def first_row(plugins: Plugins) -> dict[str, Any]:
    return (await plugins.view_data("hello.hello", HOME))["data"]["rows"][0]


JOB_MODULE = """\
import prakta_sdk


class Digest(prakta_sdk.Job):
    name = "digest"
    title = "Digest"
    default_schedule = "0 9 * * *"

    async def run(self, ctx):
        await ctx.message_agent("digest please")
"""


async def test_directory_plugin_is_discovered_and_its_view_validates(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "hello", manifest={"title": "Hello plugin"})
    plugins: Plugins = make_plugins()
    await start(plugins)

    (item,) = await plugins.list_installed()
    assert item["id"] == "hello"
    assert item["name"] == "Hello plugin"
    assert item["kind"] == "connection"
    assert item["source"] == "local"
    assert item["bundled"] is False
    assert item["loaded"] and not item["error"]
    assert item["brings"] == {"views": ["hello"]}

    assert await plugins.views("home") == [
        {
            "id": "hello.hello",
            "title": "Hello",
            "icon": "doc",
            "plugin_id": "hello",
            "plugin_name": "Hello plugin",
            "places": ["home"],
            "needs": None,
        }
    ]
    assert await plugins.views("page") == []
    data = await plugins.view_data("hello.hello", HOME)
    SHAPE.validate(data["data"])
    assert data["data"]["type"] == "rows"
    assert str(data_dir / "plugins" / "hello") in sys.path


async def test_entry_point_plugin_is_discovered_from_an_installed_distribution(
    make_plugins: Any, installed_distribution: Path
) -> None:
    plugins: Plugins = make_plugins(entry_points=None)
    await start(plugins)

    item = await plugins.get("fake_kinds")
    assert item["source"] == "entrypoint"
    assert item["bundled"] is True
    assert item["version"] == "1.2.3"
    assert item["distribution"] == "prakta-fake-kinds"
    assert item["loaded"], item["problems"]
    assert item["brings"] == {
        "jobs": ["fake_job"],
        "views": ["count"],
        "workers": ["fake_worker"],
    }

    count = await plugins.view_data("fake_kinds.count", HOME)
    assert count["data"] == {"type": "number", "value": 3, "label": "fakes", "delta": ""}
    beside = prakta_sdk.ViewTarget(bot_id="main")
    count = await plugins.view_data("fake_kinds.count", beside)
    assert count["data"]["label"] == "main"
    jobs = [j for j in await plugins.jobs() if j.plugin == "fake_kinds"]
    assert [(j.name, j.default_schedule) for j in jobs] == [("fake_job", "*/5 * * * *")]
    workers = [w for w in await plugins.workers() if w.plugin == "fake_kinds"]
    assert [w.name for w in workers] == ["fake_worker"]


WORKER_MODULE = """\
import prakta_sdk


class TitleWorker(prakta_sdk.Worker):
    name = "title_worker"

    def models(self):
        return ()

    async def check(self, machine):
        raise NotImplementedError

    async def found(self, machine):
        return ()

    async def start(self, *args, **kwargs):
        raise NotImplementedError

    async def attach(self, machine, run_id, after_line=0):
        raise NotImplementedError
"""


async def test_worker_display_title_comes_from_manifest(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(
        data_dir / "plugins",
        "title_worker",
        manifest={"title": "Title Worker", "brings": {"workers": ["title_worker:TitleWorker"]}},
        modules={"title_worker": WORKER_MODULE},
    )
    plugins: Plugins = make_plugins()
    await start(plugins)
    assert plugins.title_for_worker("title_worker") == "Title Worker"

    await plugins.disable("title_worker")
    # A session outliving the plugin's disablement still reads the stored manifest.
    assert plugins.title_for_worker("title_worker") == "Title Worker"


async def test_api_and_ui_api_mismatches_do_not_load_and_say_what_differs(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "future", manifest={"api": 9, "ui_api": 7})
    write_plugin(
        data_dir / "plugins", "former", manifest={"api": 1}, brings={"cards": ["former:Card"]}
    )
    write_plugin(data_dir / "plugins", "sloppy", manifest={"version": ""})
    write_plugin(data_dir / "plugins", "renamed", manifest={"name": "other"})
    plugins: Plugins = make_plugins()
    await start(plugins)

    future = await plugins.get("future")
    assert future["error"] and not future["loaded"]
    assert future["problems"] == [
        "api: the plugin targets plugin API 9; this Prakta runs plugin API 2",
        "ui_api: the plugin targets UI API 7; this Prakta's shell runs UI API 2",
    ]
    (problem,) = (await plugins.get("former"))["problems"]
    assert problem.startswith("api: the plugin targets plugin API 1; this Prakta runs plugin API 2")
    assert "`views`" in problem and '"api": 2' in problem
    sloppy = await plugins.get("sloppy")
    assert sloppy["problems"] == ["manifest version: '' should be non-empty"]
    renamed = await plugins.get("renamed")
    assert renamed["problems"] == ["name: the manifest says 'other' but the directory is 'renamed'"]
    assert await plugins.views() == []


def test_choice_from_is_not_an_advertised_but_unimplemented_provider_source() -> None:
    manifest = {
        "name": "hello",
        "version": "0.1.0",
        "api": prakta_sdk.API,
        "settings": [
            {
                "key": "mode",
                "title": "Mode",
                "type": "choice",
                "from": "providers",
                "options": [{"value": "a", "label": "A"}],
            }
        ],
    }
    problems = manifest_problems(manifest)
    assert any("from" in problem and "Additional properties" in problem for problem in problems)
    assert manifest_problems({**manifest, "settings": [SETTINGS["settings"][2]]}) == []
    shorthand = {**manifest, "brings": {"workers": ["codex"]}}
    assert any("not module:attr" in problem for problem in manifest_problems(shorthand))


async def test_a_plugin_that_fails_to_import_is_reported(
    view: Any, write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(
        data_dir / "plugins",
        "broken",
        manifest={"views": [view("broken", "broken_view:show", "home")]},
        modules={"broken_view": "import not_installed_anywhere\n"},
    )
    write_plugin(
        data_dir / "plugins",
        "shadow",
        manifest={"views": [view("shadow", "json:loads", "home")]},
        modules={"json": "X = 1\n"},
    )
    plugins: Plugins = make_plugins()
    await start(plugins)

    broken = await plugins.get("broken")
    assert not broken["loaded"]
    assert broken["problems"] == [
        "load: views broken: ModuleNotFoundError: No module named 'not_installed_anywhere'"
    ]
    (problem,) = (await plugins.get("shadow"))["problems"]
    assert problem.startswith("load: views shadow: module 'json' resolves to ")
    assert problem.endswith("not to this plugin's directory; rename it")


async def test_disable_is_persisted_and_enable_brings_contributions_back(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "hello")
    plugins: Plugins = make_plugins()
    await start(plugins)

    disabled = await plugins.disable("hello")
    assert disabled["enabled"] is False and disabled["loaded"] is False
    assert await plugins.views() == []
    with pytest.raises(KeyError):
        await plugins.view_data("hello.hello", HOME)

    restarted: Plugins = make_plugins()
    await restarted.start()
    assert (await restarted.get("hello"))["enabled"] is False
    assert await restarted.views() == []

    await restarted.enable("hello")
    assert [v["id"] for v in await restarted.views()] == ["hello.hello"]
    with pytest.raises(KeyError):
        await restarted.enable("nope")


SETTINGS = {
    "settings": [
        {"key": "greeting", "title": "Greeting", "type": "string", "default": "hi"},
        {"key": "count", "title": "Count", "type": "number"},
        {
            "key": "mode",
            "title": "Mode",
            "type": "choice",
            "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}],
            "default": "a",
        },
    ],
    "secrets": [{"key": "API_TOKEN", "title": "Token", "required": True}],
}


async def test_settings_resolve_defaults_validate_and_reload_the_plugin(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "hello", manifest=SETTINGS)
    plugins: Plugins = make_plugins()
    await start(plugins)
    module = sys.modules["hello_view"]
    first = await first_row(plugins)
    assert first["text"] == "hi"

    settings = await plugins.settings("hello")
    assert settings["values"] == {"greeting": "hi", "count": None, "mode": "a"}
    assert [f["key"] for f in settings["fields"]] == ["greeting", "count", "mode"]

    with pytest.raises(InvalidSettings) as bad:
        await plugins.update_settings(
            "hello", {"count": "three", "mode": "c", "colour": "red", "API_TOKEN": 5}
        )
    assert set(bad.value.errors) == {"count", "mode", "colour", "API_TOKEN"}
    assert (await plugins.settings("hello"))["values"]["count"] is None

    saved = await plugins.update_settings("hello", {"greeting": "hello", "count": 3})
    assert saved["values"] == {"greeting": "hello", "count": 3, "mode": "a"}
    after = await first_row(plugins)
    assert after["text"] == "hello"
    # Reloaded: the directory's module was imported afresh.
    assert sys.modules["hello_view"] is not module

    reset = await plugins.update_settings("hello", {"greeting": None})
    assert reset["values"]["greeting"] == "hi"

    restarted: Plugins = make_plugins()
    await restarted.start()
    assert (await restarted.settings("hello"))["values"]["count"] == 3


async def test_secrets_never_reach_settings_descriptors_or_logs(
    view_module: str,
    write_plugin: Any,
    make_plugins: Any,
    data_dir: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "s3cret-value-123"
    failing = view_module.replace(
        "    greeting = ctx.settings.get",
        "    raise RuntimeError('bad token ' + await ctx.secret('API_TOKEN'))\n"
        "    greeting = ctx.settings.get",
    )
    write_plugin(data_dir / "plugins", "hello", manifest=SETTINGS, modules={"hello_view": failing})
    plugins: Plugins = make_plugins()
    await start(plugins)
    assert (await plugins.get("hello"))["missing"] == ["API_TOKEN"]
    caplog.set_level(logging.DEBUG)

    saved = await plugins.update_settings("hello", {"API_TOKEN": secret, "greeting": "yo"})
    assert saved["secrets_configured"] == ["API_TOKEN"]
    assert "API_TOKEN" not in saved["values"]
    detail = await plugins.get("hello")
    assert detail["needs_configuration"] is False
    assert detail["secrets_schema"][0]["configured"] is True
    assert await plugins.secret("hello", "API_TOKEN") == secret
    assert await plugins.context("hello").secret("API_TOKEN") == secret

    shown = await plugins.view_data("hello.hello", HOME)
    assert shown["data"] == {"type": "markdown", "text": "", "actions": []}
    assert shown["error"] == "bad token ***"
    listed = await plugins.list_installed()
    for value in (saved, detail, listed, shown, repr(plugins.context("hello"))):
        assert secret not in json.dumps(value, default=str)
    assert secret not in caplog.text

    await plugins.update_settings("hello", {"API_TOKEN": ""})
    assert (await plugins.settings("hello"))["secrets_configured"] == []


async def test_side_views_need_what_they_are_about(
    view: Any, write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(
        data_dir / "plugins",
        "beside",
        modules={"beside_views": SIDE_MODULE},
        manifest={
            "icon": "eye",
            "views": [
                view("changes", "beside_views:changes", "side", needs="branch", icon="diff"),
                view("customer", "beside_views:customer", "side", needs="chat"),
                view("notes", "beside_views:notes", "side"),
            ],
        },
    )
    plugins: Plugins = make_plugins()
    await start(plugins)

    branch = prakta_sdk.ViewTarget(bot_id="main", path="/w/b", branch="b", base="main")
    chat = prakta_sdk.ViewTarget(bot_id="main", channel="telegram", chat_id="7")

    async def shown(target: prakta_sdk.ViewTarget) -> list[tuple[str, str]]:
        return [(v["id"], v["icon"]) for v in await plugins.views("side", target=target)]

    assert await shown(branch) == [("beside.changes", "diff"), ("beside.notes", "eye")]
    assert await shown(chat) == [("beside.customer", "eye"), ("beside.notes", "eye")]
    for view_id, _icon in await shown(branch):
        SHAPE.validate((await plugins.view_data(view_id, branch))["data"])
    changes = await plugins.view_data("beside.changes", branch)
    assert changes["data"]["base"] == "main" and changes["data"]["head"] == "b"
    with pytest.raises(ValueError, match="is not shown there"):
        await plugins.view_data("beside.changes", chat)
    with pytest.raises(ValueError, match="is not shown there"):
        await plugins.view_data("beside.notes", HOME)

    # A plugin a Bot does not use is not shown beside its conversations either.
    await plugins.set_bot_plugin("main", "beside", on=False)
    assert await shown(branch) == []


async def test_jobs_and_noeta_host_contributions(
    write_plugin: Any, make_plugins: Any, data_dir: Path, host: Any
) -> None:
    write_plugin(
        data_dir / "plugins",
        "chatty",
        brings={
            "jobs": ["chatty_parts:Digest"],
            "channels": ["chatty_parts:Pigeon"],
            "extensions": ["chatty_parts:Shout"],
        },
        modules={
            "chatty_parts": JOB_MODULE
            + textwrap.dedent(
                """\

                from noeta import Extension


                class Pigeon(prakta_sdk.Channel):
                    name = "pigeon"

                    async def run(self, stop):
                        await stop.wait()

                    async def send(self, msg):
                        return "1"


                class Shout(Extension):
                    name = "shout"
                """
            )
        },
    )
    plugins: Plugins = make_plugins()
    await start(plugins)

    (job,) = await plugins.jobs()
    assert (job.plugin, job.name, job.title, job.default_schedule) == (
        "chatty",
        "digest",
        "Digest",
        "0 9 * * *",
    )
    assert plugins.job("chatty", "digest") is job.job
    assert [c.name for c in await plugins.channels()] == ["pigeon"]
    item = await plugins.get("chatty")
    assert item["kind"] == "channel" and item["channels"] == ["pigeon"]
    assert item["restart_required"] is False

    assert [type(c).__name__ for c in host.channels] == ["ChannelRunner"]
    assert host.channels[0].name == "pigeon"
    (factory,) = host.extensions
    assert factory().name == "shout"

    disabled = await plugins.disable("chatty")
    # The extension still needs a restart; the channel stopped right away.
    assert disabled["restart_required"] is True
    assert plugins.job("chatty", "digest") is None
    assert await plugins.channels() == []
    assert host.channels == []

    await plugins.enable("chatty")
    assert [c.name for c in host.channels] == ["pigeon"]


async def test_a_stopped_channel_shows_its_sanitized_error_on_the_plugin_row(
    write_plugin: Any, make_plugins: Any, data_dir: Path, host: Any
) -> None:
    write_plugin(
        data_dir / "plugins",
        "pigeons",
        brings={"channels": ["pigeon_parts:Pigeon"]},
        modules={
            "pigeon_parts": """\
            import prakta_sdk


            class Pigeon(prakta_sdk.Channel):
                name = "pigeon"

                async def run(self, stop):
                    await stop.wait()

                async def send(self, msg):
                    return "1"
            """
        },
    )
    plugins: Plugins = make_plugins()
    await start(plugins)
    health = {"name": "pigeon", "running": False, "last_error": "RuntimeError", "restarts": 2}
    host.channel_health = lambda: [{**health, "name": "other", "last_error": "No"}, health]

    stopped = await plugins.get("pigeons")
    assert stopped["sub"] == "渠道已停止，稍后自动重启：RuntimeError"  # noqa: RUF001
    [listed] = [p for p in await plugins.list_installed() if p["id"] == "pigeons"]
    assert listed["sub"] == stopped["sub"]

    # Back in ``run``: the last error stays in health but no longer flags the row.
    health["running"] = True
    assert (await plugins.get("pigeons"))["sub"] == ""


async def test_change_listeners_hear_enable_disable_and_settings(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "hello", manifest=SETTINGS)
    plugins: Plugins = make_plugins()
    await start(plugins)
    heard: list[int] = []

    async def listener() -> None:
        heard.append(len(await plugins.jobs()))

    plugins.on_change(listener)
    await plugins.disable("hello")
    await plugins.enable("hello")
    await plugins.update_settings("hello", {"count": 1})
    assert heard == [0, 0, 0]


async def test_a_plugin_directory_removed_from_disk_is_unloaded_on_sync(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    plugin = write_plugin(data_dir / "plugins", "hello")
    plugins: Plugins = make_plugins()
    await start(plugins)
    shutil.rmtree(plugin)

    await plugins.sync_installs()
    item = await plugins.get("hello")
    assert item["loaded"] is False
    assert item["problems"] == [
        "not found any more: neither an installed package nor a plugin directory"
    ]
    assert await plugins.views() == []
    await plugins.uninstall("hello")
    assert await plugins.list_installed() == []


async def test_a_package_prakta_no_longer_comes_with_leaves_unless_it_was_used(
    write_plugin: Any, make_plugins: Any, data_dir: Path, db: Database
) -> None:
    plugins: Plugins = make_plugins()
    settings = [{"key": "a", "title": "A", "type": "string"}]
    folders = [
        write_plugin(
            data_dir / "plugins",
            name,
            manifest={"settings": settings, "enabled_by_default": name == "turned_off"},
        )
        for name in ("plain", "used", "set_up", "turned_off")
    ]
    await plugins.sync_installs()
    async with db.transaction() as conn:
        await conn.execute("UPDATE prakta.plugin_installs SET bundled = true")
    await plugins.enable("used")
    await plugins.update_settings("set_up", {"a": "b"})
    for folder in folders:
        shutil.rmtree(folder)
    assert [p["id"] for p in await plugins.sync_installs()] == [
        "set_up",
        "turned_off",
        "used",
    ]


async def test_a_plugin_marked_off_by_default_installs_disabled_and_keeps_the_owners_choice(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    write_plugin(data_dir / "plugins", "own", manifest={"enabled_by_default": False})
    plugins: Plugins = make_plugins()
    await start(plugins)
    (item,) = await plugins.list_installed()
    assert item["enabled"] is False
    assert await plugins.views() == []

    await plugins.enable("own")
    again: Plugins = make_plugins()
    await again.start()
    (item,) = await again.list_installed()
    assert item["enabled"] is True
