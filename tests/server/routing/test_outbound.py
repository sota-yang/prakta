"""Outbound: only chat-woken turns reply by themselves; the post tool."""

from __future__ import annotations

from noeta.core.events import ToolFinished
from noeta.testing import reply

from prakta.routing import Cause
from tests.server.routing.conftest import World


async def _chat(world: World, channel: str = "bot") -> dict:
    """A group bound to cs whose conversation exists (one wake answered)."""
    await world.routing.create_binding(
        {"channel": channel, "chat_id": "g1", "chat_title": "Users", "agent_id": "cs"}
    )
    world.script("cs", reply("hello"))
    await world.routing.inbound(
        world.msg("@bot hi", "m1", channel=channel, mentions_bot=True, topic_id="t7")
    )
    await world.settle()
    [conv] = await world.routing.conversations()
    return conv


async def test_chat_woken_turn_replies_to_the_waking_message(world: World) -> None:
    conv = await _chat(world)
    [out] = world.channels["bot"].sent
    assert (out.chat_id, out.text, out.reply_to_id, out.topic_id) == ("g1", "hello", "m1", "t7")
    [sent] = await world.routing.sends(conv["id"])
    assert sent["origin"] == "reply" and sent["platform_message_id"] == "bot-out-1"


async def test_owner_dm_replies_go_back_to_the_dm(world: World) -> None:
    world.script("main", reply("Sure."))
    await world.routing.inbound(
        world.msg("remind me", "d1", chat_id="owner-chat", chat_kind="dm", is_owner=True)
    )
    await world.settle()
    [out] = world.channels["bot"].sent
    assert (out.chat_id, out.text, out.reply_to_id) == ("owner-chat", "Sure.", None)
    [delivery] = await world.routing.deliveries("dm-main")
    assert delivery["speaker"] == {"kind": "owner", "id": "owner"}
    assert delivery["via"] == "bot"


async def test_turns_woken_otherwise_post_nothing(world: World) -> None:
    conv = await _chat(world)
    world.script("cs", reply("noted"), reply("merged"), reply("ok then"))
    await world.routing.owner_message("look at it later", conversation_id=conv["id"])
    await world.settle()
    await world.routing.deliver_report(conv["id"], "PR merged", Cause("worker_session", "w1"))
    await world.settle()
    await world.routing.deliver_answer(conv["id"], "yes, ship it", ask_id="a1")
    await world.settle()
    assert [m.text for m in world.channels["bot"].sent] == ["hello"]


async def test_post_to_chat_tool(world: World) -> None:
    conv = await _chat(world)
    world.script(
        "cs",
        reply("", ("post_to_chat", {"text": "fixed", "reply_to": "m1", "mention": ["u-user1"]})),
        reply("told them"),
    )
    await world.routing.deliver_report(conv["id"], "502 fixed", Cause("worker_session", "w1"))
    await world.settle()
    out = world.channels["bot"].sent[-1]
    assert (out.text, out.reply_to_id, out.mention_ids) == ("fixed", "m1", ("u-user1",))
    assert (out.chat_id, out.topic_id) == ("g1", "t7")
    assert [m.text for m in world.channels["bot"].sent] == ["hello", "fixed"]
    assert (await world.routing.sends(conv["id"]))[-1]["origin"] == "tool"


async def test_channels_without_features_get_plain_messages(world: World) -> None:
    conv = await _chat(world, channel="plain")
    world.script(
        "cs", reply("", ("post_to_chat", {"text": "fyi", "reply_to": "m1", "mention": ["u-user1"]}))
    )
    await world.routing.deliver_report(conv["id"], "done", Cause("worker_session", "w1"))
    await world.settle()
    first, second = world.channels["plain"].sent
    assert (first.text, first.reply_to_id) == ("hello", None)
    assert (second.text, second.reply_to_id, second.mention_ids) == ("fyi", None, ())


async def test_post_to_chat_from_an_owner_dm(world: World) -> None:
    world.script("main", reply("", ("post_to_chat", {"text": "x"})), reply("cannot"))
    await world.routing.owner_message("post something", agent_id="main")
    await world.settle()
    [finished] = [
        r.event for r in await world.task_events("dm-main") if isinstance(r.event, ToolFinished)
    ]
    assert finished.result.is_error
    assert "no outside chat" in finished.result.content[0].text  # type: ignore[union-attr]
    assert world.channels["bot"].sent == []

    # Once the owner wrote from a channel DM, the post goes there.
    world.script("main", reply("hi"), reply("", ("post_to_chat", {"text": "later"})))
    await world.routing.inbound(
        world.msg("hey", "d1", chat_id="owner-chat", chat_kind="dm", is_owner=True)
    )
    await world.settle()
    await world.routing.owner_message("tell me there", agent_id="main")
    await world.settle()
    assert [(m.chat_id, m.text) for m in world.channels["bot"].sent] == [
        ("owner-chat", "hi"),
        ("owner-chat", "later"),
    ]
