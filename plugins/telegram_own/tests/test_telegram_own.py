"""The Telegram own-account channel against a fake Telethon client."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from importlib.metadata import entry_points, version
from pathlib import Path

import jsonschema
import pytest
from telethon import errors
from telethon.tl.types import InputMessageEntityMentionName, InputUser

import prakta_sdk
from prakta_plugin_telegram_own import TelegramOwnChannel, history_client
from prakta_sdk import OutboundMessage

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def test_entry_point_manifest_skill_and_command() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_CHANNELS, name="telegram_own")
    assert entry.load() is TelegramOwnChannel
    (command,) = entry_points(group="console_scripts", name="prakta-telegram-history")
    assert command.load() is history_client.main
    manifest = json.loads((PLUGIN / ".noeta-plugin" / "plugin.json").read_text())
    jsonschema.validate(manifest, json.loads((REPO / "schemas" / "plugin.schema.json").read_text()))
    assert manifest["version"] == version("prakta-plugin-telegram-own")
    assert manifest["api"] == prakta_sdk.API
    assert manifest["brings"]["channels"] == [TelegramOwnChannel.name]
    [skill] = manifest["brings"]["skills"]
    skill_dir = PLUGIN / "skills" / skill
    assert f"name: {skill}\n" in (skill_dir / "SKILL.md").read_text()
    script = skill_dir / "scripts" / "history.py"
    assert script.resolve() == Path(history_client.__file__).resolve()
    assert TelegramOwnChannel.owner_account
    assert TelegramOwnChannel.supports_reply_to and TelegramOwnChannel.supports_mentions


# -- inbound mapping ---------------------------------------------------------


async def test_dm_from_someone_and_from_the_owner(own) -> None:
    theirs, mine = await own.receive("dm_in", "dm_out")
    assert (theirs.channel, theirs.chat_id, theirs.chat_kind) == ("telegram_own", "2002", "dm")
    assert (theirs.sender_id, theirs.sender_name, theirs.chat_title) == (
        "2002",
        "User4 T",
        "User4 T",
    )
    assert not theirs.is_owner
    assert theirs.at == "2026-12-17T06:01:00+00:00"
    assert (mine.chat_id, mine.chat_title) == ("2002", "User4 T")
    assert (mine.sender_id, mine.sender_name, mine.is_owner) == ("1001", "@the_owner", True)
    assert mine.text == "/ai 帮我看下日程"


async def test_group_messages(own) -> None:
    plain, mention, mine = await own.receive("group_plain", "group_mention", "group_out")
    assert (plain.chat_id, plain.chat_kind, plain.chat_title) == (
        "-1001234567890",
        "group",
        "relaydesk users",
    )
    assert (plain.sender_id, plain.sender_name, plain.message_id) == ("3003", "@user1", "301")
    assert not plain.mentions_bot and not plain.is_owner
    assert mention.mentions_bot
    assert mine.is_owner and mine.sender_id == "1001"


async def test_basic_group(own) -> None:
    msg = await own.one("basic_group")
    assert (msg.chat_id, msg.chat_kind, msg.chat_title) == ("-555", "group", "family")


async def test_reply_uses_the_quote_else_fetches_the_replied_message(own) -> None:
    quoted, fetched = await own.receive("reply_quote", "reply_fetch")
    assert (quoted.reply_to_id, quoted.quoted_text) == ("301", "502")
    assert (fetched.reply_to_id, fetched.quoted_text) == ("301", "502 since noon")
    assert own.client.reply_fetches == 1


async def test_forum_topics(own) -> None:
    first, reply = await own.receive("topic_message", "topic_reply")
    assert (first.topic_id, first.reply_to_id, first.quoted_text) == ("400", "", "")
    assert (reply.topic_id, reply.reply_to_id, reply.quoted_text) == (
        "400",
        "410",
        "billing question",
    )


async def test_media_placeholders(own) -> None:
    photo, sticker, document = await own.receive("photo", "sticker", "document")
    assert photo.text == "[photo]\nsee screenshot"
    assert sticker.text == "[sticker 👍]"
    assert document.text == "[file: trace.log]"


async def test_service_messages_and_broadcast_channels_are_skipped(own) -> None:
    assert [m.message_id for m in await own.receive("service", "news", "group_plain")] == ["301"]


async def test_lifecycle(own) -> None:
    async with own.running() as client:
        assert stat.S_IMODE(os.stat(own.socket).st_mode) == 0o600
    assert client.handlers == []
    assert client.disconnects == 1
    assert not own.socket.exists()


async def test_lost_connection_ends_run_with_an_error(own) -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(own.channel.run(stop))
    await asyncio.wait_for(own.client.ready.wait(), 5)
    own.client.disconnected.set_result(None)
    with pytest.raises(ConnectionError):
        await asyncio.wait_for(task, 5)


async def test_idle_when_not_logged_in(own) -> None:
    own.client.authorized = False
    stop = asyncio.Event()
    task = asyncio.create_task(own.channel.run(stop))
    await asyncio.sleep(0.01)
    assert not task.done() and own.client.handlers == []
    stop.set()
    await asyncio.wait_for(task, 1)


async def test_idle_without_api_credentials(host, short_dir) -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(TelegramOwnChannel(data_dir=short_dir).run(stop))
    await asyncio.sleep(0.01)
    assert not task.done()
    stop.set()
    await asyncio.wait_for(task, 1)


def test_session_file_or_session_secret(tmp_path) -> None:
    from telethon.crypto import AuthKey
    from telethon.sessions import SQLiteSession, StringSession

    from prakta_plugin_telegram_own.channel import make_client

    from_file = make_client(tmp_path / "data", 1, "hash")
    assert isinstance(from_file.session, SQLiteSession)
    assert Path(from_file.session.filename) == tmp_path / "data" / "account.session"
    from_file.session.close()
    saved = StringSession()
    saved.set_dc(2, "127.0.0.1", 443)
    saved.auth_key = AuthKey(bytes(256))
    from_secret = make_client(tmp_path / "data", 1, "hash", saved.save())
    assert isinstance(from_secret.session, StringSession)


# -- sending -------------------------------------------------------------------


def _out(**kw) -> OutboundMessage:
    fields = {"channel": "telegram_own", "chat_id": "-1001234567890", "text": "On it.", **kw}
    return OutboundMessage(**fields)


async def test_send_plain_reply_and_topic(own) -> None:
    async with own.running() as client:
        assert await own.channel.send(_out()) == "901"
        await own.channel.send(_out(reply_to_id="301"))
        await own.channel.send(_out(chat_id="-1000987654321", topic_id="400"))
        await own.channel.send(_out(chat_id="-1000987654321", topic_id="400", reply_to_id="410"))
    assert client.sent == [
        (-1001234567890, "On it.", {}),
        (-1001234567890, "On it.", {"reply_to": 301}),
        (-1000987654321, "On it.", {"reply_to": 400}),
        (-1000987654321, "On it.", {"reply_to": 410}),
    ]


async def test_send_mentions(own) -> None:
    async with own.running() as client:
        await client.emit("group_plain", "dm_in")
        await own.channel.send(_out(text="please check", mention_ids=("3003", "2002", "999")))
    [(_, text, kw)] = client.sent
    assert text == "@user1 User4 please check"
    assert kw["formatting_entities"] == [
        InputMessageEntityMentionName(0, 6, InputUser(3003, 33)),
        InputMessageEntityMentionName(7, 5, InputUser(2002, 22)),
    ]


async def test_refused_reply_falls_back_to_plain(own) -> None:
    async with own.running() as client:
        client.send_errors.append(errors.MessageIdInvalidError(request=None))
        assert await own.channel.send(_out(reply_to_id="5")) == "901"
    assert [kw for _, _, kw in client.sent] == [{"reply_to": 5}, {}]


async def test_other_errors_are_raised(own) -> None:
    async with own.running() as client:
        client.send_errors.append(errors.FloodWaitError(request=None, capture=30))
        with pytest.raises(errors.FloodWaitError):
            await own.channel.send(_out(reply_to_id="5"))


async def test_long_text_is_split_into_the_topic(own) -> None:
    async with own.running() as client:
        text = "x" * 9000
        await own.channel.send(_out(text=text, topic_id="400", reply_to_id="410"))
    assert [kw for _, _, kw in client.sent] == [
        {"reply_to": 410},
        {"reply_to": 400},
        {"reply_to": 400},
    ]
    assert "".join(t for _, t, _ in client.sent) == text


async def test_send_before_run_is_an_error(short_dir) -> None:
    with pytest.raises(RuntimeError):
        await TelegramOwnChannel(data_dir=short_dir).send(_out())


# -- history and search --------------------------------------------------------


async def _ask(own, request: dict) -> dict:
    return await asyncio.to_thread(history_client.ask, own.socket, request)


async def test_history_by_title_id_and_username(own) -> None:
    async with own.running():
        by_title = await _ask(own, {"chat": "relaydesk", "limit": 4})
        by_id = await _ask(own, {"chat": "-1001234567890", "limit": 4})
        by_name = await _ask(own, {"chat": "@user1"})
    assert by_title == by_id
    assert by_title["chat"] == {"id": "-1001234567890", "title": "relaydesk users"}
    assert [m["id"] for m in by_title["messages"]] == [306, 307, 308]
    assert by_title["messages"][0] == {
        "id": 306,
        "at": "2026-12-17T06:00:00+00:00",
        "sender_id": "3003",
        "sender": "@user1",
        "out": False,
        "text": "[photo]\nsee screenshot",
        "reply_to": None,
    }
    assert by_name["chat"]["id"] == "3003"


async def test_history_search_and_before(own) -> None:
    async with own.running():
        found = await _ask(own, {"chat": "relaydesk users", "search": "502"})
        older = await _ask(own, {"chat": "relaydesk users", "before": 303})
    assert [m["id"] for m in found["messages"]] == [301]
    assert [m["id"] for m in older["messages"]] == [301, 302]


async def test_history_errors(own) -> None:
    async with own.running():
        unknown = await _ask(own, {"chat": "nowhere"})
        ambiguous = await _ask(own, {"chat": "relay"})
        empty = await _ask(own, {})
    assert unknown == {"ok": False, "error": "no chat matches 'nowhere'"}
    assert not ambiguous["ok"] and "several chats match" in ambiguous["error"]
    assert "-1000987654321" in ambiguous["error"]
    assert not empty["ok"]


async def test_history_command_prints_chats_and_messages(own, capsys) -> None:
    async with own.running():
        listed = await asyncio.to_thread(
            history_client.main, ["--chats", "--socket", str(own.socket)]
        )
        shown = await asyncio.to_thread(
            history_client.main,
            ["relaydesk users", "--search", "same", "--socket", str(own.socket)],
        )
    out = capsys.readouterr().out
    assert listed == shown == 0
    assert "-1001234567890\tgroup\trelaydesk users" in out
    assert "-1000000000777\tchannel\trelay news" in out
    assert "# relaydesk users (-1001234567890)" in out
    assert "User4 T (#304, reply to #301): same here" in out


def test_history_command_without_the_channel(tmp_path, capsys) -> None:
    code = history_client.main(["x", "--socket", str(tmp_path / "missing.sock")])
    assert code == 2
    assert "cannot reach the telegram_own channel" in capsys.readouterr().err
