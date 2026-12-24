"""What the owner switched off for one Bot is gone from its next turn, and
from no other Bot's."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from noeta import Extension, Reminder, function_tool
from noeta.testing import reply

from prakta.noeta_host import Reach
from tests.server.noeta_host.test_noeta_host import World, skill, start
from tests.server.noeta_host.test_noeta_host import world as world  # the fixture

pytestmark = pytest.mark.asyncio


@function_tool
def post_letter() -> str:
    """Post a letter."""
    return "posted"


class PostTools(Extension):
    name = "post_tools"

    def tools(self, view: Any) -> list[Any]:
        return [post_letter]

    async def reminders(self, view: Any) -> list[Reminder]:
        return [Reminder("Letters go out at five.")]


async def ask(world: World, bot: str) -> tuple[set[str], str]:
    """The tools and the text one turn of ``bot`` sends to its model."""
    world.provider.add(reply("ok"))
    task_id = await world.host.create_task(bot, "hi")
    await world.host.wait(task_id, timeout=30)
    request = world.provider.requests[-1]
    return {t.name for t in request.tools}, "\n".join(m.text for m in request.messages)


async def test_a_bot_loses_only_what_was_switched_off_for_it(world: World) -> None:
    plugins_off: set[tuple[str, str]] = set()
    skills_off: set[tuple[str, str]] = set()
    world.host.register_reach(
        Reach(
            uses=lambda bot, plugin: (bot, plugin) not in plugins_off,
            skills_off=lambda bot: [s for b, s in skills_off if b == bot],
        )
    )
    world.host.register_extension(PostTools, plugin="post")
    letters = world.root / "post" / "skills"
    skill(letters, "letters", "How to write letters")
    skill(world.data / "skills", "write-documents", "Write documents for everyone")
    skill(world.data / "skills", "refunds", "How refunds work")
    world.host.set_plugin_skill_dirs({str(letters): "post"})
    await start(world, "main", "cs")

    for bot in ("main", "cs"):
        tools, text = await ask(world, bot)
        assert "post_letter" in tools
        assert "post:letters" in text and "refunds" in text

    plugins_off.add(("cs", "post"))
    skills_off.add(("cs", "refunds"))
    await world.host.reach_changed()

    tools, text = await ask(world, "cs")
    assert "post_letter" not in tools
    assert "post:letters" not in text and "refunds" not in text
    assert "write-documents" in text
    tools, text = await ask(world, "main")
    assert "post_letter" in tools
    assert "post:letters" in text and "refunds" in text

    plugins_off.clear()
    skills_off.clear()
    await world.host.reach_changed()
    tools, text = await ask(world, "cs")
    assert "post_letter" in tools
    assert "post:letters" in text and "refunds" in text


async def test_a_chat_goes_on_when_a_plugin_it_used_is_switched_off(world: World) -> None:
    plugins_off: set[tuple[str, str]] = set()
    world.host.register_reach(
        Reach(uses=lambda *used: used not in plugins_off, skills_off=lambda _bot: ())
    )
    world.host.register_extension(PostTools, plugin="post")
    await start(world, "cs")

    chat = ""
    seen = 0

    async def turn() -> tuple[bool, int]:
        """Whether the chat may post letters now, and the reminders it holds."""
        nonlocal chat, seen
        world.provider.add(reply("ok"))
        if chat:
            await world.host.send(chat, "again")
        else:
            chat = await world.host.create_task("cs", "hi")
        ended = await world.host.wait(chat, after=seen, timeout=30)
        assert ended.status == "waiting"
        seen = ended.last_seq
        request = world.provider.requests[-1]
        text = "\n".join(m.text for m in request.messages)
        posts = "post_letter" in {t.name for t in request.tools}
        return posts, text.count("Letters go out at five.")

    posts, reminded = await turn()
    assert posts and reminded == 1

    plugins_off.add(("cs", "post"))
    await world.host.reach_changed()
    posts, reminded = await turn()
    assert not posts and reminded == 1

    plugins_off.clear()
    await world.host.reach_changed()
    posts, reminded = await turn()
    assert posts and reminded == 2


@pytest.mark.parametrize("bot", ["main", "cs"])
async def test_a_sub_agent_keeps_within_its_bots_reach(world: World, bot: str) -> None:
    world.host.register_reach(
        Reach(uses=lambda bot, plugin: bot != "cs", skills_off=lambda _bot: ())
    )
    world.host.register_extension(PostTools, plugin="post")
    delegate = ("Agent", {"description": "x", "prompt": "go", "subagent_type": "general-purpose"})
    world.provider.add(reply("", delegate), *(reply("fine") for _ in range(4)))
    await start(world, "main", "cs")
    await world.host.create_task(bot, "hi")
    # The Bot, its sub-agent, and the Bot again after starting it.
    async with asyncio.timeout(30):
        while len(world.provider.requests) < 3:
            await asyncio.sleep(0.02)
    offered = [{t.name for t in r.tools} for r in world.provider.requests]
    assert {"Agent" in names for names in offered} == {True, False}
    assert all(("post_letter" in names) == (bot == "main") for names in offered)


async def test_mcp_servers_of_a_switched_off_plugin_are_not_configured(world: World) -> None:
    from prakta.noeta_host import plugin_entries

    reach = Reach(uses=lambda bot, plugin: bot != "cs", skills_off=lambda _bot: ())
    servers = {"docs": {"url": "https://docs.example/mcp", "plugin": "post"}}
    task = SimpleNamespace(task_id="dm-main")
    for bot, expected in (("main", {"docs": {"url": "https://docs.example/mcp"}}), ("cs", {})):
        entries = dict(plugin_entries(world.spec(bot), plugin_mcp=servers, reach=reach))
        assert entries["mcp"]["servers"](task) == expected
