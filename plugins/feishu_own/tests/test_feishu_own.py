"""The Feishu own-account channel against a fake Open API and clock."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from importlib.metadata import entry_points, version
from pathlib import Path

import jsonschema
import pytest

import prakta_sdk
from prakta_plugin_feishu_own import FeishuOwnChannel
from prakta_plugin_feishu_own.lark_cli import FeishuError, LarkCliApi, RateLimited
from prakta_sdk import OutboundMessage

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def test_entry_point_manifest_and_skill() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_CHANNELS, name="feishu_own")
    assert entry.load() is FeishuOwnChannel
    manifest = json.loads((PLUGIN / ".noeta-plugin" / "plugin.json").read_text())
    jsonschema.validate(manifest, json.loads((REPO / "schemas" / "plugin.schema.json").read_text()))
    assert manifest["version"] == version("prakta-plugin-feishu-own")
    assert manifest["api"] == prakta_sdk.API
    assert manifest["brings"]["channels"] == [FeishuOwnChannel.name]
    for skill in manifest["brings"]["skills"]:
        text = (PLUGIN / "skills" / skill / "SKILL.md").read_text()
        assert f"name: {skill}\n" in text and "--as user" in text
    assert FeishuOwnChannel.owner_account
    assert FeishuOwnChannel.supports_reply_to and FeishuOwnChannel.supports_mentions


# -- polling and mapping ---------------------------------------------------------


async def test_dm_messages_from_someone_and_from_the_owner(own) -> None:
    await own.run()
    theirs, mine = own.by_id()["om_1"], own.by_id()["om_2"]
    assert (theirs.channel, theirs.chat_id, theirs.chat_kind) == ("feishu_own", "oc_p2p_jia", "dm")
    assert (theirs.sender_id, theirs.sender_name, theirs.chat_title) == ("ou_jia", "Jia", "Jia")
    assert not theirs.is_owner
    assert theirs.at == "2026-12-17T02:00:01+00:00"
    assert (mine.sender_id, mine.sender_name, mine.is_owner) == ("ou_owner", "Owner", True)
    assert mine.text == "/ai check my calendar"


async def test_messages_from_before_the_first_poll_are_not_pushed(own) -> None:
    await own.run()
    assert "om_old" not in own.by_id()


async def test_group_mention_reply_topic_and_media(own) -> None:
    await own.run()
    got = own.by_id()
    mention, reply, topic, image = got["om_3"], got["om_4"], got["om_5"], got["om_6"]
    assert (mention.chat_kind, mention.chat_title) == ("group", "Tracking review")
    assert mention.mentions_bot and mention.text == "@Owner moved to Wednesday"
    assert not reply.mentions_bot
    assert (reply.reply_to_id, reply.topic_id) == ("om_3", "")
    assert reply.quoted_text == "@Owner moved to Wednesday"
    assert (topic.reply_to_id, topic.topic_id, topic.quoted_text) == ("", "om_3", "")
    assert image.text == "[image]"


async def test_recalled_and_system_messages_are_skipped(own) -> None:
    await own.run()
    assert not {"om_7", "om_8"} & set(own.by_id())


async def test_names_are_looked_up_once(own) -> None:
    await own.run()
    assert own.api.count("/open-apis/contact/v3/users/ou_jia") == 1
    assert own.api.count("/open-apis/contact/v3/users/ou_owner") == 0


async def test_cursor_survives_restarts_and_each_message_is_pushed_once(own, make_item) -> None:
    await own.run()
    first = [m.message_id for m in own.host.received]
    assert own.state()["chats"]["oc_review"]["cursor"] == (1797472800 + 8) * 1000
    own.api.messages["oc_review"].append(make_item("om_9", "oc_review", "ou_yi", "same ms", at=8))
    own.api.messages["oc_review"].append(make_item("om_10", "oc_review", "ou_yi", "later", at=30))
    await own.run()
    assert [m.message_id for m in own.host.received] == [*first, "om_9", "om_10"]
    await own.run()
    assert len(own.host.received) == len(first) + 2


async def test_pages_are_followed(own) -> None:
    own.api.page_size = 2
    await own.run(lambda api: len(own.host.received) >= 6)
    assert [m.message_id for m in own.host.received] == [
        "om_1",
        "om_2",
        "om_3",
        "om_4",
        "om_5",
        "om_6",
    ]


async def test_a_chat_that_becomes_active_starts_at_the_previous_refresh(own, make_item) -> None:
    await own.run()
    own.now += 300
    own.api.chats.insert(0, {"chat_id": "oc_new", "chat_mode": "group", "name": "New group"})
    own.api.messages["oc_new"] = [
        make_item("om_n0", "oc_new", "ou_yi", "long ago", at=-10),
        make_item("om_n1", "oc_new", "ou_yi", "hello all", at=120),
    ]
    await own.run()
    assert "om_n1" in own.by_id() and "om_n0" not in own.by_id()
    assert own.by_id()["om_n1"].chat_title == "New group"


async def test_rate_limit_pauses_and_resumes(own, monkeypatch) -> None:
    from prakta_plugin_feishu_own import channel as channel_module

    monkeypatch.setattr(channel_module, "RATE_LIMIT_PAUSE", 0.01)
    own.api.errors["/open-apis/im/v1/messages"] = [RateLimited(99991400, "frequency limit")]
    await own.run(lambda api: "om_6" in own.by_id())
    assert "om_1" in own.by_id()


async def test_waits_for_the_owner_to_log_in(own, monkeypatch) -> None:
    from prakta_plugin_feishu_own import channel as channel_module

    monkeypatch.setattr(channel_module, "LOGIN_RETRY_SECONDS", 0.01)
    own.api.logged_in = False
    stop = asyncio.Event()
    task = asyncio.create_task(own.channel().run(stop))
    async with asyncio.timeout(5):
        while own.api.count("/open-apis/authen/v1/user_info") < 2:
            await asyncio.sleep(0.001)
        assert own.api.count("/open-apis/im/v1/chats") == 0
        own.api.logged_in = True
        while not own.host.received:
            await asyncio.sleep(0.001)
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_refresh_aborts_mid_batch_when_stop_is_set(own, monkeypatch) -> None:
    # A cold refresh looks up every new chat one by one; each lookup is a
    # lark-cli subprocess. Without stop checks the whole serial batch held
    # server shutdown for seconds.
    own.api.chats = [
        {"chat_id": f"oc_{index}", "chat_mode": "group", "name": f"Chat {index}"}
        for index in range(20)
    ]
    detail_started = asyncio.Event()
    real_request = own.api.request
    detail_calls = 0

    async def slow_request(method, path, *, query=None, body=None):
        nonlocal detail_calls
        if path.startswith("/open-apis/im/v1/chats/oc_"):
            detail_calls += 1
            detail_started.set()
            await asyncio.sleep(0.2)
        return await real_request(method, path, query=query, body=body)

    monkeypatch.setattr(own.api, "request", slow_request)
    stop = asyncio.Event()
    task = asyncio.create_task(own.channel().run(stop))
    await asyncio.wait_for(detail_started.wait(), 5)
    stop.set()
    await asyncio.wait_for(task, 1.0)
    assert detail_calls == 1


# -- sending -------------------------------------------------------------------


def _out(**kw) -> OutboundMessage:
    fields = {"channel": "feishu_own", "chat_id": "oc_review", "text": "On it.", **kw}
    return OutboundMessage(**fields)


def _posts(api) -> list[tuple]:
    return [(path, query, body) for method, path, query, body in api.calls if method == "POST"]


async def test_send_plain_reply_topic_and_mentions(own) -> None:
    channel = await own.run()
    assert await channel.send(_out()) == "om_sent_901"
    await channel.send(_out(reply_to_id="om_3"))
    await channel.send(_out(topic_id="om_3", reply_to_id="om_5"))
    await channel.send(_out(text="please check", mention_ids=("ou_jia",)))
    plain, reply, topic, mention = _posts(own.api)
    assert plain == (
        "/open-apis/im/v1/messages",
        {"receive_id_type": "chat_id"},
        {"receive_id": "oc_review", "msg_type": "text", "content": '{"text": "On it."}'},
    )
    assert reply[0] == "/open-apis/im/v1/messages/om_3/reply"
    assert reply[2]["reply_in_thread"] is False
    assert topic[0] == "/open-apis/im/v1/messages/om_5/reply"
    assert topic[2]["reply_in_thread"] is True
    assert json.loads(mention[2]["content"]) == {
        "text": '<at user_id="ou_jia">Jia</at> please check'
    }


async def test_refused_reply_falls_back_to_plain(own) -> None:
    channel = await own.run()
    own.api.errors["/open-apis/im/v1/messages/om_gone/reply"] = [FeishuError(230011, "withdrawn")]
    assert await channel.send(_out(reply_to_id="om_gone")) == "om_sent_901"
    assert [path for path, _, _ in _posts(own.api)] == [
        "/open-apis/im/v1/messages/om_gone/reply",
        "/open-apis/im/v1/messages",
    ]


async def test_send_before_run_is_an_error(tmp_path) -> None:
    with pytest.raises(RuntimeError):
        await FeishuOwnChannel(data_dir=tmp_path).send(_out())


# -- lark-cli as the transport --------------------------------------------------------


class Runner:
    def __init__(self, *answers: tuple[int, str, str]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[list[str], str]] = []

    async def __call__(self, argv: list[str], stdin: str) -> tuple[int, str, str]:
        self.calls.append((argv, stdin))
        return self.answers.pop(0)


async def test_lark_cli_command_lines() -> None:
    ok = (0, json.dumps({"ok": True, "identity": "user", "data": {"message_id": "om_x"}}), "")
    run = Runner(ok, ok)
    api = LarkCliApi(command="/opt/lark-cli", profile="me", run=run)
    assert await api.request("GET", "/open-apis/im/v1/chats", query={"page_size": "20"}) == {
        "message_id": "om_x"
    }
    await api.request("POST", "/open-apis/im/v1/messages", body={"receive_id": "oc_1"})
    (get_argv, get_stdin), (post_argv, post_stdin) = run.calls
    assert get_argv == [
        "/opt/lark-cli",
        "--profile",
        "me",
        "api",
        "GET",
        "/open-apis/im/v1/chats",
        "--as",
        "user",
        "--format",
        "json",
        "--params",
        '{"page_size": "20"}',
    ]
    assert get_stdin == ""
    assert post_argv[-2:] == ["--data", "-"] and json.loads(post_stdin) == {"receive_id": "oc_1"}


@pytest.mark.parametrize(
    "stdout",
    [
        {"ok": True, "data": {"items": [1]}},
        {"ok": True, "data": {"code": 0, "msg": "success", "data": {"items": [1]}}},
        {"code": 0, "msg": "success", "data": {"items": [1]}},
    ],
)
async def test_lark_cli_output_shapes(stdout: dict) -> None:
    api = LarkCliApi(run=Runner((0, json.dumps(stdout), "")))
    assert await api.request("GET", "/x") == {"items": [1]}


async def test_lark_cli_errors() -> None:
    limited = {"ok": False, "error": {"type": "api", "code": 99991400, "message": "frequency"}}
    scope = {"ok": False, "error": {"type": "authorization", "code": 99991679, "message": "scope"}}
    api = LarkCliApi(
        run=Runner(
            (1, "", json.dumps(limited)),
            (1, "", json.dumps(scope)),
            (127, "", "lark-cli: command not found"),
        )
    )
    with pytest.raises(RateLimited):
        await api.request("GET", "/x")
    with pytest.raises(FeishuError) as refused:
        await api.request("GET", "/x")
    assert refused.value.code == 99991679 and not isinstance(refused.value, RateLimited)
    with pytest.raises(FeishuError, match="command not found"):
        await api.request("GET", "/x")


async def test_cancelling_run_command_kills_the_child(tmp_path, monkeypatch) -> None:
    from prakta_plugin_feishu_own.lark_cli import run_command

    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("PID_FILE", str(pid_file))
    child_code = (
        "import os,time,pathlib; "
        "pathlib.Path(os.environ['PID_FILE']).write_text(str(os.getpid())); "
        "time.sleep(30)"
    )
    task = asyncio.create_task(run_command([sys.executable, "-c", child_code], ""))
    # Wait for the child to record its pid.
    async with asyncio.timeout(5):
        while not pid_file.exists():
            await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    pid = int(pid_file.read_text())
    # The cancellation path must terminate the child, not orphan it.
    deadline = asyncio.get_running_loop().time() + 5
    while asyncio.get_running_loop().time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"cancelled child {pid} survived")
