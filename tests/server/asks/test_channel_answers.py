"""Channel ask bindings: callbacks, owner checks and numbered text answers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import pytest

import prakta_sdk as sdk
from tests.server.session_world import World, running_world


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with running_world(database_url, tmp_path) as world:
        await mark_owner_dm(world)
        yield world


async def make_ask(
    world: World,
    ask_id: str,
    question: str = "choose?",
    *,
    session_id: str = "w-answer",
    conversation_id: str = "",
) -> dict:
    if session_id not in world.workers.sessions:
        world.workers.add(session_id, conversation_id=conversation_id or None)
    view = await world.asks.create_worker_ask(
        run_id=f"run-{session_id}",
        ask_id=ask_id,
        kind="question",
        title=question,
        question=question,
        options=[{"label": "8080"}, {"label": "9090"}],
        session_id=session_id,
    )
    return view


async def mark_owner_dm(world: World) -> None:
    async with world.db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.routing_conversations"
            " (id, agent_id, place_kind, channel, chat_id, chat_kind)"
            " VALUES ('dm-main', 'main', 'owner_dm', 'bot', 'owner-chat', 'dm')"
            " ON CONFLICT (id) DO NOTHING"
        )
        await conn.execute(
            "INSERT INTO prakta.routing_messages"
            " (channel, chat_id, message_id, conversation_id, sender_id, is_owner, text, status)"
            " VALUES ('bot', 'owner-chat', 'history-owner', 'dm-main', 'u-owner', true, 'hi',"
            " 'delivered') ON CONFLICT DO NOTHING"
        )


def notification(world: World, ask_id: str) -> sdk.OutboundMessage:
    for msg in reversed(world.channel.sent):
        if any(ask_id in data for row in msg.buttons for _label, data in row):
            return msg
    raise AssertionError(f"no notification with buttons for {ask_id}")


def owner_text(
    text: str,
    message_id: str,
    *,
    chat_id: str = "owner-chat",
    chat_kind: str = "dm",
    reply_to_id: str = "",
) -> sdk.InboundMessage:
    return sdk.InboundMessage(
        channel="bot",
        chat_id=chat_id,
        chat_kind=chat_kind,
        sender_id="u-owner",
        sender_name="owner",
        is_owner=True,
        text=text,
        message_id=message_id,
        reply_to_id=reply_to_id,
    )


async def test_a_bare_owner_dm_number_answers_the_single_bound_ask(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    ask = await make_ask(world, "q-dm")
    sent = notification(world, ask["id"])

    assert sent.text.endswith(f"{ask['id']} <序号>”。")
    await world.routing.inbound(owner_text("1", "text-1"))

    answered = await world.asks.get(ask["id"])
    assert answered["state"] == "answered"
    assert answered["answer"]["option_index"] == 0
    assert world.workers.answers == [("run-w-answer", "q-dm", "8080")]


async def test_an_out_of_range_number_is_refused_in_the_owners_own_numbering(
    world: World,
) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    ask = await make_ask(world, "q-range")

    await world.routing.inbound(owner_text("5", "text-5"))

    assert (await world.asks.get(ask["id"]))["state"] == "open"
    assert world.channel.sent[-1].text == "没有第 5 个选项。"


async def test_multiple_dm_asks_require_a_reply_or_explicit_id(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    first = await make_ask(world, "q-first", "first?")
    second = await make_ask(world, "q-second", "second?")
    first_notice_id = await _stored_message_id(world, first["id"])

    await world.routing.inbound(owner_text("1", "text-ambiguous"))
    assert (await world.asks.get(first["id"]))["state"] == "open"
    assert (await world.asks.get(second["id"]))["state"] == "open"
    assert world.workers.answers == []

    await world.routing.inbound(owner_text("2", "text-reply", reply_to_id=first_notice_id))
    assert (await world.asks.get(first["id"]))["answer"]["option_index"] == 1
    assert (await world.asks.get(second["id"]))["state"] == "open"
    assert world.workers.answers == [("run-w-answer", "q-first", "9090")]


async def test_an_owner_dm_number_ignores_an_ask_notified_in_a_group(world: World) -> None:
    await world.asks.set_notify_target("bot", "g1")
    ask = await make_ask(world, "q-group-only")
    sent = len(world.channel.sent)

    assert not await world.asks.handle_text(owner_text("1", "dm-text"))

    assert (await world.asks.get(ask["id"]))["state"] == "open"
    assert world.workers.answers == []
    assert len(world.channel.sent) == sent


async def test_a_number_replying_to_another_message_stays_conversation(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    ask = await make_ask(world, "q-dm-reply")
    sent = len(world.channel.sent)

    reply = owner_text("2", "dm-reply", reply_to_id="agent-own-message")
    assert not await world.asks.handle_text(reply)

    assert (await world.asks.get(ask["id"]))["state"] == "open"
    assert world.workers.answers == []
    assert len(world.channel.sent) == sent


async def test_a_failed_topic_lookup_leaves_the_notification_pending(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")

    async def broken_topic(*_args: object) -> str:
        raise RuntimeError("topic lookup failed")

    monkeypatch.setattr(world.asks, "_notification_topic", broken_topic)
    ask = await make_ask(world, "q-topic-failure")
    assert [a["id"] for a in await world.asks.pending_notifications("bot")] == [ask["id"]]

    monkeypatch.undo()
    assert await world.asks.flush_notifications() == 1
    assert notification(world, ask["id"]).chat_id == "owner-chat"


async def test_ask_notification_keeps_the_source_topic(world: World) -> None:
    async with world.db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.routing_conversations"
            " (id, agent_id, place_kind, channel, chat_id, topic_id, chat_kind, outsider)"
            " VALUES ('chat-topic-a', 'main', 'chat', 'bot', 'g1', 't-a', 'group', true)"
        )
    await world.asks.set_notify_target("bot", "g1")

    ask = await make_ask(world, "q-topic", session_id="w-topic", conversation_id="chat-topic-a")
    sent = notification(world, ask["id"])
    assert (sent.chat_id, sent.topic_id) == ("g1", "t-a")
    async with world.db.transaction() as conn:
        row = await conn.execute(
            "SELECT topic_id FROM prakta.ask_notifications WHERE ask_id = %s", (ask["id"],)
        )
        value = await row.fetchone()
        assert value is not None and value[0] == "t-a"

    # A worker session with no routing conversation does not borrow that topic.
    worker_ask = await make_ask(world, "q-worker")
    assert notification(world, worker_ask["id"]).topic_id is None


async def test_group_number_without_replying_to_the_notification_is_rejected(
    world: World,
) -> None:
    await world.asks.set_notify_target("bot", "g1")
    ask = await make_ask(world, "q-group-number")

    await world.routing.inbound(owner_text("1", "group-text", chat_id="g1", chat_kind="group"))

    assert (await world.asks.get(ask["id"]))["state"] == "open"
    assert world.workers.answers == []
    assert any("回复对应 ask 通知" in m.text for m in world.channel.sent)


async def test_group_callback_requires_owner_and_exact_notification(world: World) -> None:
    await world.asks.set_notify_target("bot", "g1")
    ask = await make_ask(world, "q-group-callback")
    sent = notification(world, ask["id"])
    message_id = await _stored_message_id(world, ask["id"])

    outsider = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{ask['id']}:0",
            channel="bot",
            chat_id="g1",
            user_id="u-user1",
            message_id=message_id,
            is_owner=False,
            chat_kind="group",
        )
    )
    assert outsider.handled and not outsider.ok and not outsider.clear
    assert (await world.asks.get(ask["id"]))["state"] == "open"

    owner = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{ask['id']}:0",
            channel="bot",
            chat_id="g1",
            user_id="u-owner",
            message_id=message_id,
            is_owner=True,
            chat_kind="group",
        )
    )
    assert owner.ok and owner.clear
    assert (await world.asks.get(ask["id"]))["state"] == "answered"
    assert sent.chat_id == "g1"


async def test_callback_data_cannot_answer_another_asks_message(world: World) -> None:
    await world.asks.set_notify_target("bot", "g1")
    first = await make_ask(world, "q-a", "A?")
    second = await make_ask(world, "q-b", "B?")
    second_message = await _stored_message_id(world, second["id"])

    result = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{first['id']}:0",
            channel="bot",
            chat_id="g1",
            user_id="u-owner",
            message_id=second_message,
            is_owner=True,
            chat_kind="group",
        )
    )

    assert not result.ok and not result.clear
    assert (await world.asks.get(first["id"]))["state"] == "open"
    assert (await world.asks.get(second["id"]))["state"] == "open"
    assert world.workers.answers == []


async def test_legacy_unbound_group_button_fails_closed(world: World) -> None:
    await world.asks.set_notify_target("bot", "g1")
    ask = await make_ask(world, "q-legacy-group")
    async with world.db.transaction() as conn:
        await conn.execute("DELETE FROM prakta.ask_notifications WHERE ask_id = %s", (ask["id"],))

    result = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{ask['id']}:0",
            channel="bot",
            chat_id="g1",
            user_id="u-owner",
            message_id="old-message",
            is_owner=True,
            chat_kind="group",
        )
    )

    assert not result.ok
    assert (await world.asks.get(ask["id"]))["state"] == "open"


async def test_legacy_unbound_owner_dm_button_still_answers(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    ask = await make_ask(world, "q-legacy-dm")
    async with world.db.transaction() as conn:
        await conn.execute("DELETE FROM prakta.ask_notifications WHERE ask_id = %s", (ask["id"],))

    result = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{ask['id']}:0",
            channel="bot",
            chat_id="owner-chat",
            user_id="",
            message_id="old-message",
        )
    )

    assert result.ok and result.clear
    assert (await world.asks.get(ask["id"]))["state"] == "answered"


async def test_failed_dispatch_reopens_the_ask_and_keeps_the_keyboard(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    ask = await make_ask(world, "q-failure")
    message_id = await _stored_message_id(world, ask["id"])

    async def fail_answer(run_id: str, ask_id: str, answer: str) -> None:
        raise RuntimeError("worker unavailable")

    monkeypatch.setattr(world.workers, "answer", fail_answer)
    result = await world.routing.callback(
        sdk.CallbackEvent(
            data=f"ask:{ask['id']}:0",
            channel="bot",
            chat_id="owner-chat",
            user_id="u-owner",
            message_id=message_id,
            is_owner=True,
            chat_kind="dm",
        )
    )

    assert result.handled and not result.ok and not result.clear
    row = await world.asks.raw(ask["id"])
    assert row["status"] == "open" and row["answered_at"] is None


async def _stored_message_id(world: World, ask_id: str) -> str:
    async with world.db.transaction() as conn:
        row = await conn.execute(
            "SELECT message_id FROM prakta.ask_notifications WHERE ask_id = %s", (ask_id,)
        )
        value = await row.fetchone()
    assert value is not None
    return str(value[0])


async def test_what_waited_at_night_is_sent_in_the_morning(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    world.asks.clock = lambda: datetime(2026, 1, 5, 23, 30)

    held = await make_ask(world, "q-night")
    assert world.channel.sent == []

    world.asks.clock = lambda: datetime(2026, 1, 6, 8, 0)
    await world.asks.flush_notifications()
    assert notification(world, held["id"])


async def test_quiet_hours_are_checked_and_can_be_switched_off(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    world.asks.clock = lambda: datetime(2026, 1, 5, 2, 0)
    ask = await make_ask(world, "q-off")
    assert world.channel.sent == []

    with pytest.raises(ValueError):
        await world.asks.set_quiet_hours({"from": "25 o'clock"})
    await world.asks.set_quiet_hours({"on": False})

    assert notification(world, ask["id"])
    assert await world.asks.quiet_hours() == {"on": False, "from": "23:00", "to": "08:00"}
