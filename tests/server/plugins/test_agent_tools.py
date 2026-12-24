"""Plugins' actions as a Bot's tools, and asking the owner first."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from prakta.plugins import RUN_ACTION, PluginActions, Plugins
from tests.server.plugins.conftest import start
from tests.server.plugins.test_actions import plugins as plugins  # the fixture

pytestmark = pytest.mark.asyncio


class Asked(list[dict[str, Any]]):
    async def __call__(self, **ask: Any) -> str:
        self.append(ask)
        return str(ask["ask_id"])


async def _session_of(task_id: str) -> str:
    return task_id.split(".")[0]


@pytest.fixture
def asked() -> Asked:
    return Asked()


@pytest.fixture
def actions(plugins: Plugins, asked: Asked) -> PluginActions:
    return PluginActions(
        plugins,
        asked,
        is_outsider=lambda task: task.task_id.startswith("chat-"),
        agent_of=lambda state: state.agent,
        session_of=_session_of,
    )


def view(bot: str = "main", task_id: str = "dm-main", parent: str | None = None) -> Any:
    return SimpleNamespace(state=SimpleNamespace(agent=bot, task_id=task_id, parent_id=parent))


def call(task_id: str = "dm-main.2", call_id: str = "c1") -> Any:
    return SimpleNamespace(task_id=task_id, root_id=task_id, call_id=call_id)


async def test_a_bot_is_offered_what_it_may_start(plugins: Plugins, actions: PluginActions) -> None:
    offered = {t.name: t for t in actions.tools(view())}
    assert set(offered) == {"post_send", "post_peek"}
    assert offered["post_send"].input_schema == {
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "To The id of a chat."},
            "text": {"type": "string", "description": "Text", "default": "hi"},
        },
        "required": ["to"],
    }
    assert "owner is asked first" in offered["post_send"].description
    assert "owner is asked first" not in offered["post_peek"].description

    await plugins.set_bot_plugin("cs", "post", actions={"send": "off"})
    assert [t.name for t in actions.tools(view("cs"))] == ["post_peek"]
    await plugins.set_bot_plugin("cs", "post", on=False)
    assert actions.tools(view("cs")) == []
    assert len(actions.tools(view("main"))) == 2
    # Other people in the chat, or a sub-agent: owner-only actions are not there.
    assert actions.tools(view(task_id="chat-1")) == []
    assert actions.tools(view(parent="dm-main")) == []


async def test_each_tool_has_a_name_of_its_own(
    write_plugin: Any, make_plugins: Any, data_dir: Path
) -> None:
    module = "async def run(ctx, input):\n    return ''\n"
    for plugin, actions in (("mail", ("box_open", "x" * 70)), ("mail_box", ("open", "y"))):
        declared = [{"name": n, "title": n, "run": f"{plugin}_parts:run"} for n in actions]
        write_plugin(
            data_dir / "plugins",
            plugin,
            manifest={"actions": declared},
            modules={f"{plugin}_parts": module},
        )
    plugins = make_plugins()
    await start(plugins)
    offered = PluginActions(
        plugins,
        Asked(),
        is_outsider=lambda _: False,
        agent_of=lambda state: state.agent,
        session_of=_session_of,
    ).tools(view())
    names = [t.name for t in offered]
    assert len(set(names)) == 4 and max(map(len, names)) == 64
    assert {"mail_box_open", "mail_box_y"} < set(names)


async def test_an_ask_first_action_runs_once_after_the_owner_agrees(
    plugins: Plugins, actions: PluginActions, asked: Asked
) -> None:
    (send, _peek) = sorted(actions.tools(view()), key=lambda t: t.name, reverse=True)
    out = await send.run({"to": "telegram:7"}, call())
    assert not out.is_error and "has been asked" in out.content[0].text
    assert await plugins.action_runs("dm-main") == []
    (ask,) = asked
    assert (ask["action"], ask["session_id"], ask["title"]) == (RUN_ACTION, "dm-main", "Send")
    assert ask["facts"] == [{"label": "To", "text": "telegram:7"}, {"label": "Text", "text": "hi"}]

    told = await actions.apply(ask["spec"])
    assert "sent to telegram:7" in told
    assert await actions.apply(ask["spec"]) == told
    (run,) = await plugins.action_runs("dm-main")
    assert (run["caller"], run["input"]) == ("bot", {"to": "telegram:7", "text": "hi"})

    # The same call replayed after a restart is the same ask.
    await send.run({"to": "telegram:7"}, call())
    assert asked[1]["ask_id"] == ask["ask_id"]

    failed = await actions.apply(
        {**ask["spec"], "run_id": "other", "values": {"to": "nobody", "text": ""}}
    )
    assert "执行失败" in failed and "no such chat" in failed


async def test_an_allowed_action_runs_at_once(
    plugins: Plugins, actions: PluginActions, asked: Asked
) -> None:
    await plugins.set_bot_plugin("main", "post", actions={"send": "allow"})
    send = next(t for t in actions.tools(view()) if t.name == "post_send")
    out = await send.run({"to": "telegram:7", "text": "yo"}, call())
    assert out.content[0].text == "sent to telegram:7"
    (run,) = await plugins.action_runs("dm-main")
    assert out.meta == {"action_run": run["id"]}
    assert asked == []

    out = await send.run({"text": "yo"}, call(call_id="c2"))
    assert out.is_error and "to: is required" in out.content[0].text
    # Taken away while the Bot was still working with the old list.
    await plugins.set_bot_plugin("main", "post", actions={"send": "off"})
    out = await send.run({"to": "telegram:7"}, call(call_id="c3"))
    assert out.is_error
    assert len(await plugins.action_runs("dm-main")) == 1
