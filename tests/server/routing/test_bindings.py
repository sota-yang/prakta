"""Binding CRUD, defaults and resolution (Decisions 13-14)."""

from __future__ import annotations

import pytest
from noeta.testing import reply

from tests.server.routing.conftest import World
from tests.spec.contract import assert_matches


async def test_group_binding_defaults_to_at_and_dm_rules_to_all(world: World) -> None:
    group = await world.routing.create_binding(
        {"channel": "bot", "chat_id": "g1", "chat_title": "Users", "agent_id": "cs"}
    )
    assert group["match_type"] == "group"
    assert group["chat_kind"] == "group"
    assert group["wake_mode"] == "mention"  # the API name of `at`
    assert group["match"] == "Users"
    assert group["note_version"] == 0

    dms = await world.routing.create_binding(
        {
            "channel": "bot_own",
            "match_type": "allowlist_dms",
            "agent_id": "cs",
            "allowlist": ["u-user1", "u-user5"],
        }
    )
    assert dms["chat_kind"] == "dm"
    assert dms["wake_mode"] is None
    assert dms["allowlist_size"] == 2

    every = await world.routing.update_binding(group["id"], {"wake_mode": "all"})
    assert every["wake_mode"] == "every_message"
    again = await world.routing.update_binding(group["id"], {"wake_mode": "mention"})
    assert again["wake_mode"] == "mention"

    assert_matches("listBindings", 200, {"items": await world.routing.list_bindings()})


async def test_binding_validation_and_crud(world: World) -> None:
    with pytest.raises(ValueError, match="unknown agent"):
        await world.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "x"})
    with pytest.raises(ValueError, match="chat_id"):
        await world.routing.create_binding(
            {"channel": "bot", "match_type": "group", "agent_id": "cs"}
        )
    with pytest.raises(ValueError, match="match_type"):
        await world.routing.create_binding(
            {"channel": "bot", "match_type": "nope", "agent_id": "cs"}
        )

    created = await world.routing.upsert_binding(
        {"channel": "bot", "chat_id": "g1", "agent_id": "cs", "group_note": "be brief"}
    )
    assert created["note_version"] == 1
    same = await world.routing.upsert_binding(
        {"channel": "bot", "chat_id": "g1", "agent_id": "work"}
    )
    assert same["id"] == created["id"]
    assert same["agent_id"] == "work"
    assert same["note_version"] == 1  # unchanged note keeps its version
    noted = await world.routing.update_binding(created["id"], {"group_note": "be kind"})
    assert noted["note_version"] == 2

    assert [b["id"] for b in await world.routing.list_bindings(channel="bot")] == [created["id"]]
    assert await world.routing.list_bindings(channel="other") == []
    await world.routing.delete_binding(created["id"])
    with pytest.raises(KeyError):
        await world.routing.get_binding(created["id"])
    with pytest.raises(KeyError):
        await world.routing.delete_binding(created["id"])


async def test_resolution_defaults_to_main_for_owner_dms(world: World) -> None:
    owner_dm = world.msg("hi", "d1", chat_id="owner-chat", chat_kind="dm", is_owner=True)
    route = await world.routing.resolve(owner_dm)
    assert route is not None
    assert route["agent_id"] == "main"
    assert route["conversation_id"] == "dm-main"
    assert route["place_kind"] == "owner_dm"

    await world.routing.create_binding(
        {"channel": "bot", "match_type": "owner_dm", "agent_id": "work"}
    )
    route = await world.routing.resolve(owner_dm)
    assert route is not None and route["agent_id"] == "work"

    await world.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "cs"})
    in_group = await world.routing.resolve(world.msg("hello", "g-1"))
    assert in_group is not None
    assert in_group["agent_id"] == "cs"
    assert in_group["place_kind"] == "chat"
    assert in_group["wakes"] is False  # `at`, no mention
    called = await world.routing.resolve(world.msg("@bot hello", "g-2", mentions_bot=True))
    assert called is not None and called["wakes"] is True


async def test_unbound_strangers_and_groups_are_ignored(world: World) -> None:
    stranger_dm = world.msg("hi", "s1", chat_id="u-x", chat_kind="dm", sender_id="u-x")
    unbound_group = world.msg("hi all", "s2", chat_id="g9")
    owner_in_unbound_group = world.msg("hi", "s3", chat_id="g9", is_owner=True)
    for msg in (stranger_dm, unbound_group, owner_in_unbound_group):
        assert await world.routing.resolve(msg) is None
        await world.routing.inbound(msg)
    assert await world.routing.conversations() == []
    assert world.noeta.sends == []

    # Both chats are listed for binding, the latest message's sender with each.
    unbound = await world.routing.unbound_chats()
    assert_matches("listUnboundChats", 200, {"items": unbound})
    by_chat = {u["chat_id"]: u for u in unbound}
    assert set(by_chat) == {"u-x", "g9"}
    assert by_chat["u-x"]["chat_kind"] == "dm" and by_chat["u-x"]["last_sender_id"] == "u-x"
    assert by_chat["g9"]["chat_kind"] == "group" and by_chat["g9"]["chat_title"] == "Users"
    assert by_chat["g9"]["last_sender_is_owner"] is True

    # A chat bound since is no longer listed.
    await world.routing.create_binding({"channel": "bot", "chat_id": "g9", "agent_id": "cs"})
    assert [u["chat_id"] for u in await world.routing.unbound_chats()] == ["u-x"]


async def test_the_owners_at_in_an_unbound_group_reaches_the_assistant(world: World) -> None:
    world.script("main", reply("我在"))
    stranger = world.msg("@bot are you there", "s1", chat_id="g9", mentions_bot=True)
    called = world.msg(
        "@bot 帮我看看这个群在聊什么", "s2", chat_id="g9", is_owner=True, mentions_bot=True
    )
    slash = world.msg("/ai 还有一件事", "s3", chat_id="g9", is_owner=True)

    assert await world.routing.resolve(stranger) is None
    await world.routing.inbound(stranger)
    assert await world.routing.conversations() == []

    route = await world.routing.resolve(called)
    assert route is not None
    assert (route["agent_id"], route["place_kind"], route["wakes"]) == ("main", "chat", True)
    assert route["binding_id"] is None
    await world.routing.inbound(called)
    await world.settle()

    [conv] = await world.routing.conversations()
    assert conv["agent_id"] == "main" and conv["place"]["chat_id"] == "g9"
    assert conv["chat_kind"] == "group"
    # A conversation with other people in it: restricted like a bound group.
    assert world.routing.is_outsider(conv["id"])
    assert "帮我看看这个群在聊什么" in world.model("main").seen()
    assert "are you there" not in world.model("main").seen()
    [sent] = world.channels["bot"].sent
    assert sent.chat_id == "g9" and sent.text == "我在"

    world.script("main", reply("好的"))
    route = await world.routing.resolve(slash)
    assert route is not None and route["agent_id"] == "main"
    await world.routing.inbound(slash)
    await world.settle()
    assert "还有一件事" in world.model("main").last_user_text()
    assert "/ai" not in world.model("main").last_user_text()

    [unbound] = await world.routing.unbound_chats()
    assert unbound["chat_id"] == "g9" and unbound["last_sender_is_owner"] is True


async def test_allowlisted_dms_reach_their_agent(world: World) -> None:
    await world.routing.create_binding(
        {
            "channel": "bot_own",
            "match_type": "allowlist_dms",
            "agent_id": "cs",
            "allowlist": ["u-1"],
        }
    )
    listed = world.msg(
        "hello", "a1", channel="bot_own", chat_id="u-1", chat_kind="dm", sender_id="u-1"
    )
    other = world.msg(
        "hello", "a2", channel="bot_own", chat_id="u-2", chat_kind="dm", sender_id="u-2"
    )
    route = await world.routing.resolve(listed)
    assert route is not None and route["agent_id"] == "cs" and route["wakes"] is True
    assert await world.routing.resolve(other) is None


async def test_chat_conversations_are_outsider_ones_and_owner_ones_are_not(
    world: World,
) -> None:
    await world.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "cs"})
    await world.routing.inbound(world.msg("@bot hi", "m1", mentions_bot=True))
    owner_dm = await world.routing.owner_message("hello", agent_id="cs")
    job = await world.routing.job_conversation("cs", "daily")
    await world.settle()

    chat = next(c for c in await world.routing.conversations() if c["kind"] == "chat")
    assert world.noeta.outside == {chat["id"]}
    assert world.routing.is_outsider(chat["id"])
    assert not world.routing.is_outsider(owner_dm.conversation_id)
    assert not world.routing.is_outsider(job["id"])

    # A restart hands the host the chat conversations recorded before.
    world.noeta.outside.clear()
    await world.routing.start()
    assert world.noeta.outside == {chat["id"]}
