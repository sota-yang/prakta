"""The Telegram bot channel against a fake Bot API and a fake host."""

from __future__ import annotations

import json
import logging
from importlib.metadata import entry_points, version
from pathlib import Path

import httpx
import jsonschema
import pytest

import prakta_sdk
from prakta_plugin_telegram import TelegramChannel
from prakta_plugin_telegram.bot_api import HttpBotApi, TelegramError
from prakta_sdk import OutboundMessage

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def test_entry_point_manifest_and_skill() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_CHANNELS, name="telegram")
    assert entry.load() is TelegramChannel
    manifest = json.loads((PLUGIN / ".noeta-plugin" / "plugin.json").read_text())
    jsonschema.validate(manifest, json.loads((REPO / "schemas" / "plugin.schema.json").read_text()))
    assert manifest["version"] == version("prakta-plugin-telegram")
    assert manifest["api"] == prakta_sdk.API
    assert manifest["brings"]["channels"] == [TelegramChannel.name]
    for skill in manifest["brings"]["skills"]:
        assert f"name: {skill}\n" in (PLUGIN / "skills" / skill / "SKILL.md").read_text()
    assert TelegramChannel.supports_reply_to and TelegramChannel.supports_mentions
    assert not TelegramChannel.owner_account


# -- inbound mapping ---------------------------------------------------------


async def test_dm_from_owner(tg) -> None:
    msg = await tg.one("dm_owner")
    assert (msg.channel, msg.chat_id, msg.chat_kind) == ("telegram", "1001", "dm")
    assert (msg.sender_id, msg.sender_name, msg.chat_title) == ("1001", "@the_owner", "@the_owner")
    assert msg.is_owner
    assert msg.text == "第 3 条细说下"
    assert msg.message_id == "11"
    assert msg.at == "2026-12-17T02:00:00+00:00"


async def test_dm_from_stranger_uses_full_name(tg) -> None:
    msg = await tg.one("dm_stranger")
    assert not msg.is_owner
    assert (msg.sender_name, msg.chat_title, msg.chat_kind) == ("User4 T", "User4 T", "dm")


async def test_group_message(tg) -> None:
    msg = await tg.one("group_plain")
    assert (msg.chat_id, msg.chat_kind) == ("-1001234567890", "group")
    assert msg.chat_title == "relaydesk users"
    assert (msg.sender_id, msg.sender_name) == ("3003", "@user1")
    assert not msg.mentions_bot and not msg.reply_to_id and not msg.topic_id


@pytest.mark.parametrize(
    ("name", "mentions"),
    [
        ("group_mention", True),
        ("group_mention_after_emoji", True),
        ("group_command", True),
        ("group_text_mention", True),
        ("reply_to_bot", True),
        ("group_mention_other", False),
        ("group_plain", False),
    ],
)
async def test_mentions_bot(tg, name: str, mentions: bool) -> None:
    assert (await tg.one(name)).mentions_bot is mentions


async def test_reply_carries_the_quote_or_the_replied_text(tg) -> None:
    quoted, to_bot, to_photo = await tg.receive(
        "reply_with_quote", "reply_to_bot", "reply_to_photo"
    )
    assert (quoted.reply_to_id, quoted.quoted_text) == ("301", "502 since noon")
    assert (to_bot.reply_to_id, to_bot.quoted_text) == ("299", "Looking into it.")
    assert (to_photo.reply_to_id, to_photo.quoted_text) == ("290", "[photo]\nerror page")


async def test_forum_topic(tg) -> None:
    first, reply = await tg.receive("topic_message", "topic_reply")
    assert (first.topic_id, first.reply_to_id, first.quoted_text) == ("400", "", "")
    assert (reply.topic_id, reply.reply_to_id) == ("400", "410")
    assert reply.quoted_text == "billing question"


async def test_media_becomes_placeholders(tg) -> None:
    photo, sticker, document = await tg.receive("photo_caption", "sticker", "document")
    assert photo.text == "[photo]\nsee screenshot"
    assert sticker.text == "[sticker 👍]"
    assert document.text == "[file: trace.log]"


async def test_anonymous_admin_speaks_as_the_group(tg) -> None:
    msg = await tg.one("anonymous_admin")
    assert (msg.sender_id, msg.sender_name) == ("-1001234567890", "relaydesk users")


async def test_service_messages_and_channel_posts_are_skipped(tg) -> None:
    received = await tg.receive("service_join", "channel_post", "group_plain")
    assert [m.message_id for m in received] == ["301"]


async def test_unreadable_update_is_skipped(tg) -> None:
    api = tg.api([[{"update_id": 1, "message": {"chat": {"type": "private"}, "text": "x"}}]])
    await tg.run(api)
    assert tg.host.received == []
    assert json.loads((tg.data_dir / "state.json").read_text())["offset"] == 2


# -- offset and unpushed messages -------------------------------------------


async def test_offset_is_persisted_and_resumed(tg) -> None:
    first = tg.api([tg.updates("group_plain", "group_mention", first_id=70)])
    await tg.run(first)
    assert first.method_calls("getUpdates")[0]["offset"] == 0
    state = json.loads((tg.data_dir / "state.json").read_text())
    assert state == {"offset": 72, "pending": []}

    second = tg.api()
    await tg.run(second)
    [poll] = second.method_calls("getUpdates")
    assert poll["offset"] == 72
    assert poll["allowed_updates"] == ["message", "callback_query"]


async def test_inline_button_press_is_routed_to_host(tg) -> None:
    callback = {
        "id": "cb-1",
        "from": {"id": 1001, "first_name": "Owner"},
        "message": {"message_id": 55, "chat": {"id": "-10001"}},
        "data": "ask:a-abc123:0",
    }
    api = tg.api([[{"update_id": 90, "callback_query": callback}]])
    await tg.run(api)

    assert len(tg.host.callbacks) == 1
    event = tg.host.callbacks[0]
    assert event.data == "ask:a-abc123:0"
    assert event.channel == "telegram"
    assert event.chat_id == "-10001"
    assert event.user_id == "1001"
    assert event.message_id == "55"
    assert event.is_owner is True
    assert event.chat_kind == ""  # the fixture omits chat.type; the host verifies
    assert api.method_calls("answerCallbackQuery")[0]["callback_query_id"] == "cb-1"
    markup = api.method_calls("editMessageReplyMarkup")[0]
    assert markup["message_id"] == 55


async def test_a_failed_ask_callback_keeps_the_keyboard_and_shows_an_alert(tg) -> None:
    callback = {
        "id": "cb-failed",
        "from": {"id": 3003, "first_name": "User1"},
        "message": {
            "message_id": 56,
            "message_thread_id": 7,
            "chat": {"id": "-10001", "type": "supergroup"},
        },
        "data": "ask:a-abc123:0",
    }
    tg.host.callback_result = prakta_sdk.CallbackResult(handled=True, ok=False, toast="still open")
    api = tg.api([[{"update_id": 91, "callback_query": callback}]])
    await tg.run(api)

    event = tg.host.callbacks[0]
    assert event.is_owner is False and event.chat_kind == "group" and event.topic_id == "7"
    answer = api.method_calls("answerCallbackQuery")[0]
    assert answer["text"] == "still open" and answer["show_alert"] is True
    assert api.method_calls("editMessageReplyMarkup") == []


async def test_send_renders_inline_keyboard(tg) -> None:
    api = tg.api()
    channel = tg.channel(api)
    msg = prakta_sdk.OutboundMessage(
        channel="telegram",
        chat_id="1001",
        text="waiting: merge?",
        buttons=((("合并", "ask:a-1:0"), ("先不", "ask:a-1:1")),),
    )
    await channel.send(msg)
    sent = api.method_calls("sendMessage")[0]
    keyboard = sent["reply_markup"]["inline_keyboard"]
    assert keyboard[0][0]["text"] == "合并"
    assert keyboard[0][0]["callback_data"] == "ask:a-1:0"


async def test_unpushed_messages_are_kept_capped_and_retried(tg, monkeypatch) -> None:
    from prakta_plugin_telegram import channel as channel_module

    monkeypatch.setattr(channel_module, "PENDING_CAP", 2)
    tg.host.failures = 5  # the three pushes, then the retry before the next poll
    await tg.run(tg.api([tg.updates("group_plain", "group_mention", "reply_to_bot")]))
    pending = json.loads((tg.data_dir / "state.json").read_text())["pending"]
    assert [p["message_id"] for p in pending] == ["302", "307"]
    assert tg.host.received == []

    await tg.run(tg.api())
    assert [m.message_id for m in tg.host.received] == ["302", "307"]
    assert json.loads((tg.data_dir / "state.json").read_text())["pending"] == []


async def test_refused_poll_is_retried(tg) -> None:
    refused = TelegramError(429, "Too Many Requests", retry_after=0.01)
    api = tg.api([refused, tg.updates("dm_owner")])
    await tg.run(api)
    assert [m.message_id for m in tg.host.received] == ["11"]


async def test_idle_without_a_token(host, tmp_path) -> None:
    import asyncio

    host.secrets.clear()
    stop = asyncio.Event()
    task = asyncio.create_task(TelegramChannel(data_dir=tmp_path).run(stop))
    await asyncio.sleep(0.01)
    assert not task.done()
    stop.set()
    await asyncio.wait_for(task, 1)


# -- sending -------------------------------------------------------------------


def _out(**kw) -> OutboundMessage:
    fields = {"channel": "telegram", "chat_id": "-1001234567890", "text": "On it.", **kw}
    return OutboundMessage(**fields)


async def test_send_plain(tg) -> None:
    api = tg.api()
    channel = await tg.run(api)
    assert await channel.send(_out()) == "901"
    assert api.method_calls("sendMessage") == [{"chat_id": "-1001234567890", "text": "On it."}]


async def test_send_reply_into_topic(tg) -> None:
    api = tg.api()
    channel = await tg.run(api)
    await channel.send(_out(reply_to_id="410", topic_id="400"))
    [params] = api.method_calls("sendMessage")
    assert params["message_thread_id"] == 400
    assert params["reply_parameters"] == {"message_id": 410, "allow_sending_without_reply": True}


async def test_send_mentions_people_seen(tg) -> None:
    api = tg.api([tg.updates("group_plain", "dm_stranger")])
    channel = await tg.run(api)
    await channel.send(_out(text="please check", mention_ids=("3003", "2002")))
    [params] = api.method_calls("sendMessage")
    assert params["text"] == "@user1 User4 please check"
    assert params["entities"] == [
        {
            "type": "text_mention",
            "offset": 0,
            "length": 6,
            "user": {"id": 3003, "is_bot": False, "first_name": "@user1"},
        },
        {
            "type": "text_mention",
            "offset": 7,
            "length": 5,
            "user": {"id": 2002, "is_bot": False, "first_name": "User4"},
        },
    ]


async def test_refused_reply_falls_back_to_plain(tg) -> None:
    api = tg.api()
    api.send_errors.append(TelegramError(400, "Bad Request: message thread not found"))
    channel = await tg.run(api)
    assert await channel.send(_out(reply_to_id="5", topic_id="9")) == "901"
    refused, plain = api.method_calls("sendMessage")
    assert "message_thread_id" in refused
    assert plain == {"chat_id": "-1001234567890", "text": "On it."}


async def test_other_errors_are_raised(tg) -> None:
    api = tg.api()
    api.send_errors.append(TelegramError(403, "Forbidden: bot was kicked"))
    channel = await tg.run(api)
    with pytest.raises(TelegramError):
        await channel.send(_out(reply_to_id="5"))


async def test_long_text_is_split_and_the_first_id_returned(tg) -> None:
    api = tg.api()
    channel = await tg.run(api)
    text = ("line\n" * 1000) + "x" * 5000
    assert await channel.send(_out(text=text, reply_to_id="7")) == "901"
    sent = api.method_calls("sendMessage")
    assert len(sent) == 3
    assert all(len(p["text"]) <= 4096 for p in sent)
    assert "".join(p["text"] for p in sent).replace("\n", "") == text.replace("\n", "")
    assert "reply_parameters" in sent[0] and "reply_parameters" not in sent[1]


async def test_send_before_run_is_an_error(tmp_path) -> None:
    with pytest.raises(RuntimeError):
        await TelegramChannel(data_dir=tmp_path).send(_out())


# -- the HTTP client -----------------------------------------------------------


async def test_http_client_results_errors_and_redacted_logs(caplog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"id": 42}})
        return httpx.Response(
            429,
            json={
                "ok": False,
                "error_code": 429,
                "description": "Too Many Requests: retry after 3",
                "parameters": {"retry_after": 3},
            },
        )

    api = HttpBotApi("123:secret", transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.INFO, logger="httpx"):
        assert await api.call("getMe", {}) == {"id": 42}
        with pytest.raises(TelegramError) as refused:
            await api.call("getUpdates", {"offset": 1})
    await api.aclose()
    assert (refused.value.code, refused.value.retry_after) == (429, 3.0)
    assert "123:secret" not in caplog.text
