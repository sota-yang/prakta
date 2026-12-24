"""Actions, events, what a Bot may use, model sources and openers — through
the ``Plugins`` facade with a plugin directory that declares each."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta.db import Database
from prakta.plugins import ActionFailed, InvalidSettings, PluginEvent, Plugins, manifest_problems
from tests.server.plugins.conftest import start

MODULE = """\
import prakta_sdk

RUNS = []


async def send(ctx, input):
    RUNS.append((ctx.caller, ctx.bot_id, ctx.task_id, input, ctx.settings["tone"]))
    if input["to"] == "nobody":
        raise RuntimeError("no such chat " + await ctx.secret("TOKEN"))
    return prakta_sdk.ActionResult(
        text=f"sent to {input['to']}",
        shape=prakta_sdk.Markdown(text=input["text"], actions=(prakta_sdk.Button("peek"),)),
    )


async def peek(ctx, input):
    await ctx.emit("message", key="m1", text="hello from ada", data={"who": "ada"})
    return "nothing new"


async def odd(ctx, input):
    RUNS.append("odd")
    if input["what"] == "number":
        return 7
    if input["what"] == "nul":
        return "sent\\0"
    if input["what"] == "nan":
        shape = prakta_sdk.Metrics(items=(prakta_sdk.Metric("n", float("nan")),))
        return prakta_sdk.ActionResult(text="sent", shape=shape)
    if input["what"] == "nul shape":
        return prakta_sdk.ActionResult(text="sent", shape=prakta_sdk.Markdown(text="a\\0b"))
    return prakta_sdk.ActionResult(text="sent", shape=prakta_sdk.Rows(rows=(prakta_sdk.Row(9),)))


async def relay(ctx):
    if not ctx.settings["address"]:
        raise RuntimeError("no address yet")
    if ctx.settings["address"] == "odd":
        return prakta_sdk.ModelSource(api="anthropic", base_url="", models=({"id": "x"},))
    return prakta_sdk.ModelSource(
        api="anthropic",
        base_url=ctx.settings["address"],
        models=(prakta_sdk.SourceModel("small-1", context_window=1000),),
    )


async def lines(ctx, file):
    with open(file.path) as handle:
        again = (prakta_sdk.Button("send", {"to": "ada"}),)
        rows = tuple(prakta_sdk.Row(line.strip(), actions=again) for line in handle)
        return prakta_sdk.Rows(rows=rows)
"""

MANIFEST = {
    "title": "Post",
    "icon": "mail",
    "actions": [
        {
            "name": "send",
            "title": "Send",
            "description": "Send a message.",
            "input": [
                {"key": "to", "title": "To", "type": "chat", "required": True},
                {"key": "text", "title": "Text", "type": "text", "default": "hi"},
            ],
            "ask": True,
            "run": "post_parts:send",
        },
        {"name": "peek", "title": "Peek", "by": ["bot"], "run": "post_parts:peek"},
        {
            "name": "odd",
            "title": "Odd",
            "by": ["owner"],
            "input": [{"key": "what", "title": "What", "type": "string", "required": True}],
            "run": "post_parts:odd",
        },
    ],
    "events": [{"name": "message", "title": "New message", "data": {"who": "Sender"}}],
    "brings": {
        "models": [{"name": "relay", "run": "post_parts:relay"}],
        "openers": [
            {"name": "log", "title": "Log", "extensions": ["log"], "run": "post_parts:lines"}
        ],
    },
    "settings": [
        {"key": "tone", "title": "Tone", "type": "string", "scope": "bot", "default": "short"},
        {"key": "address", "title": "Address", "type": "string"},
        {"key": "watch", "title": "Watch", "type": "list", "of": "project"},
        {"key": "at", "title": "At", "type": "time", "default": "08:30"},
    ],
    "secrets": [{"key": "TOKEN", "title": "Token"}],
}


@pytest.fixture
async def plugins(write_plugin: Any, make_plugins: Any, data_dir: Path) -> Plugins:
    write_plugin(data_dir / "plugins", "post", manifest=MANIFEST, modules={"post_parts": MODULE})
    made: Plugins = make_plugins()
    await start(made)
    assert (await made.get("post"))["problems"] == []
    return made


async def test_an_action_runs_with_checked_input_and_is_recorded(plugins: Plugins) -> None:
    run = await plugins.run_action(
        "post.send", {"to": "telegram:7"}, caller="bot", bot_id="main", task_id="c1", run_id="r1"
    )
    assert (run["status"], run["text"], run["title"]) == ("done", "sent to telegram:7", "Send")
    # A plugin names its own actions; whoever draws the button needs the id.
    button = {"action": "post.peek", "input": {}, "label": ""}
    assert run["shape"] == {"type": "markdown", "text": "hi", "actions": [button]}
    # The same run id is one run, also when its answer got lost and it is asked for again.
    again = await plugins.run_action("post.send", {"to": "other"}, caller="bot", run_id="r1")
    assert again == run
    assert await plugins.action_runs("c1") == [run]

    with pytest.raises(InvalidSettings, match="to: is required") as refused:
        await plugins.run_action("post.send", {"cc": "x"}, caller="owner")
    assert refused.value.errors == {"cc": "is not an input of this action", "to": "is required"}
    with pytest.raises(KeyError):
        await plugins.run_action("post.nope", {}, caller="owner")


async def test_a_failing_action_is_recorded_without_its_secret(plugins: Plugins) -> None:
    await plugins.set_secret("post", "TOKEN", "s3cret")
    with pytest.raises(ActionFailed, match=r"no such chat \*\*\*"):
        await plugins.run_action("post.send", {"to": "nobody"}, caller="owner", task_id="c1")
    (run,) = await plugins.action_runs("c1")
    assert (run["status"], run["text"], run["shape"]) == ("failed", "no such chat ***", None)


async def test_an_action_that_worked_is_done_whatever_it_returned(
    plugins: Plugins, caplog: pytest.LogCaptureFixture
) -> None:
    for what, text, problem in (
        ("number", "", "returned int"),
        ("row", "sent", "rows/0/text"),
        ("nul", "sent", ""),
        ("nan", "sent", "not JSON compliant"),
        ("nul shape", "sent", "unsupported Unicode"),
    ):
        run = await plugins.run_action("post.odd", {"what": what}, caller="owner")
        assert (run["status"], run["text"], run["shape"]) == ("done", text, None)
        assert problem in caplog.text


async def test_a_run_the_last_process_left_open_ends_failed(
    plugins: Plugins, make_plugins: Any, db: Database
) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.action_runs (id, plugin, action, caller, session_id, status) "
            "VALUES ('r1', 'post', 'send', 'bot', 'c1', 'running')"
        )
    await make_plugins().start()
    (run,) = await plugins.action_runs("c1")
    assert run["status"] == "failed" and run["text"]


async def test_grants_say_what_each_bot_may_start(plugins: Plugins, make_plugins: Any) -> None:
    send, peek, odd = (plugins.action(f"post.{n}") for n in ("send", "peek", "odd"))
    assert [plugins.action_mode("main", a) for a in (send, peek, odd)] == ["ask", "allow", "off"]

    await plugins.set_bot_plugin("main", "post", actions={"send": "allow", "peek": "off"})
    await plugins.set_bot_plugin("cs", "post", on=False)
    for made in (plugins, make_plugins()):
        await start(made)
        assert [made.action_mode("main", a) for a in (send, peek)] == ["allow", "off"]
        assert made.action_mode("cs", send) == "off"
        assert made.action_mode("work", send) == "ask"

    (main,) = plugins.bot_plugins("main")
    assert (main["plugin_id"], main["on"]) == ("post", True)
    assert [(a["id"], a["mode"]) for a in main["actions"]] == [
        ("post.send", "allow"),
        ("post.peek", "off"),
    ]
    # Off as a whole keeps what was chosen per action for when it is on again.
    (cs,) = plugins.bot_plugins("cs")
    assert cs["on"] is False and cs["actions"][0]["mode"] == "off"
    await plugins.set_bot_plugin("main", "post", actions={"send": None})
    assert plugins.action_mode("main", send) == "ask"

    with pytest.raises(KeyError):
        await plugins.set_bot_plugin("main", "post", actions={"odd": "allow"})
    with pytest.raises(ValueError, match="mode must be one of"):
        await plugins.set_bot_plugin("main", "post", actions={"send": "always"})  # type: ignore[dict-item]


async def test_a_bot_has_its_own_value_of_a_bot_scoped_field(plugins: Plugins) -> None:
    await plugins.update_settings("post", {"tone": "plain", "watch": ["prakta"], "at": "18:00"})
    await plugins.set_bot_plugin("cs", "post", values={"tone": "warm"})
    assert plugins.context("post", bot_id="cs").settings["tone"] == "warm"
    assert plugins.context("post", bot_id="main").settings["tone"] == "plain"
    assert plugins.context("post").settings["watch"] == ["prakta"]
    (cs,) = plugins.bot_plugins("cs")
    assert [f["key"] for f in cs["fields"]] == ["tone"] and cs["values"] == {"tone": "warm"}

    await plugins.set_bot_plugin("cs", "post", values={"tone": None})
    assert plugins.context("post", bot_id="cs").settings["tone"] == "plain"
    with pytest.raises(InvalidSettings, match="address: is not a setting"):
        await plugins.set_bot_plugin("cs", "post", values={"address": "x"})
    with pytest.raises(InvalidSettings, match="at: must be a time like 08:30"):
        await plugins.update_settings("post", {"at": "25:00"})


async def test_copying_and_forgetting_what_a_bot_may_use(plugins: Plugins) -> None:
    await plugins.set_bot_plugin("cs", "post", actions={"send": "allow"}, values={"tone": "warm"})
    await plugins.grants.set_skill("cs", "refund", False)
    await plugins.grants.copy("cs", "cs-2")
    assert plugins.action_mode("cs-2", plugins.action("post.send")) == "allow"
    assert plugins.context("post", bot_id="cs-2").settings["tone"] == "warm"
    assert plugins.grants.skills_off("cs-2") == {"refund"}

    await plugins.grants.forget("cs-2")
    assert plugins.action_mode("cs-2", plugins.action("post.send")) == "ask"
    assert plugins.grants.skills_off("cs-2") == set()
    assert plugins.grants.skills_off("cs") == {"refund"}


async def test_an_event_reaches_listeners_once_per_key(plugins: Plugins) -> None:
    heard: list[PluginEvent] = []

    async def failing(event: PluginEvent) -> None:
        raise RuntimeError("a listener of another block broke")

    async def listen(event: PluginEvent) -> None:
        heard.append(event)

    plugins.on_event(failing)
    plugins.on_event(listen)
    for _ in range(2):
        await plugins.run_action("post.peek", {}, caller="bot", bot_id="main")
    assert heard == [
        PluginEvent("post", "message", "m1", text="hello from ada", data={"who": "ada"})
    ]
    assert [e["id"] for e in plugins.events()] == ["post.message"]
    with pytest.raises(ValueError, match="declares no event 'gone'"):
        await plugins.context("post").emit("gone", key="x")


async def test_model_sources_and_openers(plugins: Plugins, tmp_path: Path) -> None:
    (source,) = await plugins.model_sources()
    assert (source.plugin, source.title, source.source) == ("post", "Post", None)
    assert source.error == "no address yet"
    await plugins.update_settings("post", {"address": "https://models.example.com"})
    (source,) = await plugins.model_sources()
    assert source.source is not None
    assert [m.id for m in source.source.models] == ["small-1"]

    # A plugin's mistake is told as such; and only what a source is asked
    # with makes it worth asking again.
    asked_with = await plugins.model_inputs()
    await plugins.grants.set_mode("main", "post", "", "off")
    assert await plugins.model_inputs() == asked_with
    await plugins.update_settings("post", {"address": "odd"})
    assert await plugins.model_inputs() != asked_with
    (source,) = await plugins.model_sources()
    assert source.source is None and "not a SourceModel" in source.error

    (opener,) = plugins.openers()
    assert opener["extensions"] == ["log"]
    path = tmp_path / "build.log"
    path.write_text("one\ntwo\n")
    file = prakta_sdk.OpenedFile(path=str(path), name="build.log", work_dir=str(tmp_path))
    shape = await plugins.open_file(opener["id"], file)
    assert [(r["text"], r["actions"][0]["action"]) for r in shape["rows"]] == [
        ("one", "post.send"),
        ("two", "post.send"),
    ]


async def test_another_plugin_of_the_same_name_starts_from_nothing(
    plugins: Plugins, write_plugin: Any, data_dir: Path
) -> None:
    heard: list[PluginEvent] = []

    async def hear(event: PluginEvent) -> None:
        heard.append(event)

    plugins.on_event(hear)
    await plugins.grants.set_mode("main", "post", "send", "allow")
    await plugins.grants.set_values("main", "post", {"tone": "long"})
    await plugins.context("post").emit("message", key="m1", text="one")
    await plugins.uninstall("post")
    assert plugins.grants.values("main", "post") == {}

    write_plugin(data_dir / "plugins", "post", manifest=MANIFEST, modules={"post_parts": MODULE})
    await plugins.sync_installs()
    await plugins.enable("post")
    assert plugins.action_mode("main", plugins.action("post.send")) == "ask"
    await plugins.context("post").emit("message", key="m1", text="another one")
    assert [e.text for e in heard] == ["one", "another one"]


async def test_disabling_the_plugin_takes_everything_it_declares(plugins: Plugins) -> None:
    await plugins.disable("post")
    assert plugins.actions() == [] and plugins.events() == [] and plugins.openers() == []
    assert await plugins.model_sources() == []
    assert plugins.bot_plugins("main") == []


def test_a_name_declared_twice_or_a_function_that_is_not_one_is_a_problem() -> None:
    manifest = {"name": "post", "version": "1", "api": prakta_sdk.API}
    twice = [{"name": "a", "title": "A"}, {"name": "a", "title": "B"}]
    assert manifest_problems({**manifest, "events": twice}) == ["events: 'a' is declared twice"]
    action = {"name": "a", "title": "A", "run": "just_a_module"}
    (problem,) = manifest_problems({**manifest, "actions": [action]})
    assert problem.startswith("manifest actions/0/run: 'just_a_module' does not match")
    misplaced = {**manifest, "openers": [{**action, "extensions": ["x"]}]}
    assert manifest_problems(misplaced) == ['openers: write it inside "brings"']
