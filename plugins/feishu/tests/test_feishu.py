"""The Feishu bot channel against a fake Open API and event source."""

from __future__ import annotations

import asyncio
import json
from importlib.metadata import entry_points, version
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

import prakta_sdk
from prakta_plugin_feishu import FeishuChannel, FeishuOwnChannel
from prakta_plugin_feishu.api import FeishuError, LarkApi
from prakta_plugin_feishu.content import markdown
from prakta_plugin_feishu.events import dispatcher
from prakta_plugin_feishu.lark_cli import BOT_PROFILE
from prakta_sdk import OutboundMessage

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


def test_entry_point_manifest_and_skill() -> None:
    for channel in (FeishuChannel, FeishuOwnChannel):
        (entry,) = entry_points(group=prakta_sdk.ENTRY_CHANNELS, name=channel.name)
        assert entry.load() is channel
    manifest = json.loads((PLUGIN / ".noeta-plugin" / "plugin.json").read_text())
    jsonschema.validate(manifest, json.loads((REPO / "schemas" / "plugin.schema.json").read_text()))
    assert manifest["version"] == version("prakta-plugin-feishu")
    assert manifest["api"] == prakta_sdk.API
    assert manifest["brings"]["channels"] == [FeishuChannel.name, FeishuOwnChannel.name]
    [skill] = manifest["brings"]["skills"]
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text()
    assert f"name: {skill}\n" in text
    assert f"--profile {BOT_PROFILE} --as bot" in text
    assert FeishuChannel.supports_reply_to and FeishuChannel.supports_mentions
    assert not FeishuChannel.owner_account


# -- inbound mapping ---------------------------------------------------------


async def test_dm_from_owner_and_stranger(fs) -> None:
    owner, stranger = await fs.receive("p2p_owner", "p2p_stranger")
    assert (owner.channel, owner.chat_id, owner.chat_kind) == ("feishu", "oc_p2p_owner", "dm")
    assert (owner.sender_id, owner.sender_name, owner.chat_title) == ("ou_owner", "Owner", "Owner")
    assert owner.is_owner and owner.text == "明天的会改到几点"
    assert owner.message_id == "om_p2p_1"
    assert owner.at == "2026-12-17T02:00:00+00:00"
    assert not stranger.is_owner and stranger.chat_title == "Yi"
    assert "/open-apis/im/v1/chats/oc_p2p_owner" not in fs.api.paths()


async def test_owner_matched_by_union_id(fs) -> None:
    fs.host.settings_by_channel["feishu"] = {"owner_id": "on_owner"}
    assert (await fs.one("p2p_owner")).is_owner


async def test_group_message_names_are_looked_up_once(fs) -> None:
    first, second = await fs.receive("group_plain", "group_mention_other")
    assert (first.chat_id, first.chat_kind, first.chat_title) == (
        "oc_duty",
        "group",
        "Data on-call",
    )
    assert (first.sender_id, first.sender_name) == ("ou_lin", "User1")
    assert not first.mentions_bot and not first.reply_to_id and not first.topic_id
    assert second.text == "@Yi ping" and not second.mentions_bot
    assert fs.api.paths("GET").count("/open-apis/contact/v3/users/ou_lin") == 1
    assert fs.api.paths("GET").count("/open-apis/im/v1/chats/oc_duty") == 1


async def test_mention_of_the_bot(fs) -> None:
    msg = await fs.one("group_mention_bot")
    assert msg.mentions_bot
    assert msg.text == "@Prakta please look"


async def test_rich_text_post(fs) -> None:
    msg = await fs.one("group_post")
    assert msg.text == "Release\n@Prakta see notes\n[image]"
    assert msg.mentions_bot


async def test_reply_carries_the_replied_text(fs) -> None:
    msg = await fs.one("group_reply")
    assert (msg.reply_to_id, msg.topic_id) == ("om_g_1", "")
    assert msg.quoted_text == "@Prakta 今日新工单 3 个"


async def test_threads_and_topics(fs) -> None:
    in_thread, reply, first = await fs.receive("thread_message", "thread_reply", "topic_first_post")
    assert (in_thread.topic_id, in_thread.reply_to_id, in_thread.quoted_text) == ("om_t_1", "", "")
    assert (reply.topic_id, reply.reply_to_id) == ("om_t_1", "om_t_2")
    assert reply.quoted_text == "moved to Wednesday"
    assert (first.topic_id, first.reply_to_id) == ("om_t_9", "")
    assert "/open-apis/im/v1/messages/om_t_1" not in fs.api.paths()


async def test_pictures_and_files_can_be_fetched(fs) -> None:
    image, document, post = await fs.receive("image", "file", "group_post")
    assert image.text == "[image]" and [f.name for f in image.files] == ["image.png"]
    assert document.text == "[file: tickets.xlsx]"
    assert [f.name for f in post.files] == ["image-1.png"]

    channel = await fs.run()
    fs.api.calls.clear()
    assert await channel.fetch(document, document.files[0]) == b"content"
    [(_, path, query, _)] = fs.api.calls
    assert path == "/open-apis/im/v1/messages/om_g_7/resources/file_v3_1"
    assert query == {"type": "file"}


async def test_a_quoted_picture_comes_along(fs) -> None:
    fs.api.messages["om_g_1"] = {
        "msg_type": "image",
        "body": {"content": json.dumps({"image_key": "img_q"})},
    }
    msg = await fs.one("group_reply")
    assert msg.quoted_text == "[image]"
    assert [f.id for f in msg.files] == ["om_g_1/image/img_q"]


async def test_a_message_a_bot_answers_gets_a_reaction(fs) -> None:
    await fs.receive("group_mention_bot")
    fs.host.answers = False
    await fs.receive("group_plain")
    reactions = [(path, body) for _, path, _, body in fs.api.calls if path.endswith("/reactions")]
    assert reactions == [
        (
            "/open-apis/im/v1/messages/om_g_2/reactions",
            {"reaction_type": {"emoji_type": "OnIt"}},
        )
    ]


async def test_own_messages_and_other_events_are_skipped(fs) -> None:
    received = await fs.receive("from_bot", "other_event", "group_plain")
    assert [m.message_id for m in received] == ["om_g_1"]


async def test_failed_inbound_is_persisted_and_retried_after_restart(fs) -> None:
    fs.host.inbound_failures = 1
    await fs.receive("p2p_owner")
    assert fs.host.received == []
    pending = json.loads((fs.data_dir / "pending.json").read_text())
    assert [m["message_id"] for m in pending["pending"]] == ["om_p2p_1"]

    await fs.run()
    [msg] = fs.host.received
    assert msg.message_id == "om_p2p_1"
    assert json.loads((fs.data_dir / "pending.json").read_text()) == {"pending": []}


async def test_card_callback_uses_operator_and_message_context(fs) -> None:
    fs.host.callback_result = prakta_sdk.CallbackResult(handled=True, ok=False, toast="still open")
    channel = await fs.run()
    await channel._on_event(
        {
            "header": {"event_type": "card.action.trigger"},
            "event": {
                "operator": {"open_id": "ou_owner"},
                "context": {
                    "open_chat_id": "oc_duty",
                    "open_message_id": "om_card_1",
                },
                "action": {"tag": "button", "value": {"data": "ask:a-abc:0"}},
            },
        }
    )

    [event] = fs.host.callbacks
    assert event.data == "ask:a-abc:0"
    assert event.user_id == "ou_owner" and event.is_owner is True
    assert event.chat_id == "oc_duty" and event.message_id == "om_card_1"
    method, path, _query, body = fs.api.calls[-1]
    assert method == "POST" and path.endswith("/reply")
    assert _markdown(body) == "still open"


async def test_unknown_names_fall_back_to_the_open_id(fs) -> None:
    del fs.api.users["ou_yi"]
    msg = await fs.one("p2p_stranger")
    assert (msg.sender_name, msg.chat_title) == ("ou_yi", "ou_yi")


async def test_it_is_only_wanted_with_a_bot(plugin_context) -> None:
    channel = FeishuChannel()
    assert await channel.wanted(plugin_context(FEISHU_APP_ID="a", FEISHU_APP_SECRET="b"))
    assert not await channel.wanted(plugin_context(FEISHU_APP_ID="a"))


async def test_lark_cli_gets_the_bots_credentials(fs) -> None:
    await fs.run()
    init = "config init --name prakta-feishu --app-id cli_test --app-secret-stdin --brand feishu"
    assert fs.lark_cli.calls == [(["lark-cli", *init.split()], "s3cret")]
    # The channel works without it.
    fs.lark_cli.missing = True
    assert [m.message_id for m in await fs.receive("group_plain")] == ["om_g_1"]


# -- sending -------------------------------------------------------------------


def _out(**kw) -> OutboundMessage:
    fields = {"channel": "feishu", "chat_id": "oc_duty", "text": "On it.", **kw}
    return OutboundMessage(**fields)


def _markdown(body: dict) -> str:
    assert body["msg_type"] == "post"
    return json.loads(body["content"])["zh_cn"]["content"][-1][0]["text"]


async def test_send_into_the_chat(fs) -> None:
    channel = await fs.run()
    assert await channel.send(_out(text="## Done\n- one")) == "om_sent_901"
    [(path, query, body)] = fs.api.sent()
    assert (path, query) == ("/open-apis/im/v1/messages", {"receive_id_type": "chat_id"})
    assert body["receive_id"] == "oc_duty" and _markdown(body) == "**Done**\n- one"


def test_markdown_as_a_message_shows_it() -> None:
    text = "# A **b**\n| Name | State |\n|---|:-:|\n| x | ok |\n| y | |\n```\n# kept\n```\na | b"
    assert markdown(text).splitlines() == [
        "**A b**",
        "- **x**  State：ok",  # noqa: RUF001
        "- **y**",
        "```",
        "# kept",
        "```",
        "a | b",
    ]


@pytest.mark.parametrize(
    ("fields", "path", "in_thread"),
    [
        ({"reply_to_id": "om_g_1"}, "/open-apis/im/v1/messages/om_g_1/reply", False),
        ({"topic_id": "om_t_1"}, "/open-apis/im/v1/messages/om_t_1/reply", True),
        (
            {"topic_id": "om_t_1", "reply_to_id": "om_t_3"},
            "/open-apis/im/v1/messages/om_t_3/reply",
            True,
        ),
    ],
)
async def test_send_reply_and_topic(fs, fields: dict, path: str, in_thread: bool) -> None:
    channel = await fs.run()
    await channel.send(_out(**fields))
    [(sent_path, _, body)] = fs.api.sent()
    assert sent_path == path
    assert _markdown(body) == "On it." and body["reply_in_thread"] is in_thread


async def test_send_mentions_people(fs) -> None:
    channel = await fs.run("group_plain")
    await channel.send(_out(text="please check", mention_ids=("ou_lin", "ou_new")))
    [(_, _, body)] = fs.api.sent()
    assert json.loads(body["content"])["zh_cn"]["content"] == [
        [{"tag": "at", "user_id": "ou_lin"}, {"tag": "at", "user_id": "ou_new"}],
        [{"tag": "md", "text": "please check"}],
    ]


async def test_what_the_platform_refuses_goes_as_text(fs) -> None:
    channel = await fs.run("group_plain")
    fs.api.refuse[("POST", "/open-apis/im/v1/messages")] = FeishuError(230001, "invalid content")
    await channel.send(_out(text="**hi**", mention_ids=("ou_lin",)))
    [_, (_, _, body)] = fs.api.sent()
    assert body["msg_type"] == "text"
    assert json.loads(body["content"]) == {"text": '<at user_id="ou_lin">User1</at> **hi**'}
    fs.api.calls.clear()
    await channel.send(_out(text="长" * 20_000))
    [(_, _, body)] = fs.api.sent()
    assert body["msg_type"] == "text"


async def test_refused_reply_goes_into_the_chat(fs) -> None:
    channel = await fs.run()
    fs.api.refuse[("POST", "/open-apis/im/v1/messages/om_gone/reply")] = FeishuError(
        230011, "The message was withdrawn."
    )
    assert await channel.send(_out(reply_to_id="om_gone")) == "om_sent_901"
    assert [path for path, _, _ in fs.api.sent()] == [
        "/open-apis/im/v1/messages/om_gone/reply",
        "/open-apis/im/v1/messages",
    ]


async def test_a_question_is_a_card_until_it_is_answered(fs) -> None:
    channel = await fs.run()
    buttons = ((("发布", "ask:a-1:0"),), (("再等等", "ask:a-1:1"),))
    message_id = await channel.send(_out(text="发布吗", buttons=buttons))
    [(_, _, body)] = fs.api.sent()
    assert body["msg_type"] == "interactive"
    text, first, second = json.loads(body["content"])["body"]["elements"]
    assert text == {"tag": "markdown", "content": "发布吗"}
    assert first["text"]["content"] == "发布" and second["text"]["content"] == "再等等"
    [behavior] = second["behaviors"]

    fs.host.callback_result = prakta_sdk.CallbackResult(handled=True, ok=True, clear=True)
    press = {
        "header": {"event_type": "card.action.trigger"},
        "event": {
            "operator": {"open_id": "ou_owner"},
            "context": {"open_chat_id": "oc_duty", "open_message_id": message_id},
            "action": {"tag": "button", "value": behavior["value"]},
        },
    }
    await channel._on_event(press)
    assert fs.host.callbacks[0].data == "ask:a-1:1"
    method, path, _, body = fs.api.calls[-1]
    assert (method, path) == ("PATCH", f"/open-apis/im/v1/messages/{message_id}")
    [left] = json.loads(body["content"])["body"]["elements"]
    assert left["content"] == "发布吗\n\n**已选择：再等等**"  # noqa: RUF001


async def test_send_before_run_is_an_error() -> None:
    with pytest.raises(RuntimeError):
        await FeishuChannel().send(_out())


# -- the lark-oapi seams -----------------------------------------------------------


@pytest.mark.filterwarnings("ignore::DeprecationWarning")  # raised inside lark-oapi's import
def test_sdk_dispatcher_hands_over_the_payload_as_sent(fs) -> None:
    import lark_oapi as lark

    payload = fs.events["group_mention_bot"]
    got: list[dict] = []
    request = lark.RawRequest()
    request.uri = "/"
    request.headers = {}
    request.body = json.dumps(payload).encode()
    assert dispatcher(got.append).do(request).status_code == 200
    assert got == [payload]


async def test_a_download_is_told_from_an_error_by_its_status() -> None:
    api = LarkApi("cli_test", "s3cret")

    def answering(status: int, content: bytes, code: int | None) -> SimpleNamespace:
        raw = SimpleNamespace(status_code=status, content=content)
        reply = SimpleNamespace(raw=raw, code=code, msg="gone")
        return SimpleNamespace(request=lambda request: reply)

    api._client = answering(200, b'{"mine": 1}', None)
    assert await api.download("/x", query={"type": "file"}) == b'{"mine": 1}'
    api._client = answering(400, b"{}", 234003)
    with pytest.raises(FeishuError, match="gone"):
        await api.download("/x", query={"type": "file"})


async def test_open_api_errors_become_feishu_errors() -> None:
    api = LarkApi("cli_test", "s3cret")

    def answering(body: dict) -> SimpleNamespace:
        raw = SimpleNamespace(content=json.dumps(body).encode())
        reply = SimpleNamespace(raw=raw, code=body["code"], msg="")
        return SimpleNamespace(request=lambda request: reply)

    api._client = answering({"code": 0, "data": {"name": "Data on-call"}})
    chat = await api.request("GET", "/open-apis/im/v1/chats/oc_duty")
    assert chat["data"] == {"name": "Data on-call"}
    api._client = answering({"code": 99991400, "msg": "request trigger frequency limit"})
    with pytest.raises(FeishuError) as refused:
        await api.request("GET", "/open-apis/im/v1/chats/oc_duty")
    assert refused.value.code == 99991400


class _FakeWsClient:
    """Stands in for lark-oapi's WebSocket client: delivers ``payloads``
    through the dispatcher it is given, then blocks on its module loop."""

    payloads: list[dict] = []  # noqa: RUF012
    made: list[_FakeWsClient] = []  # noqa: RUF012
    fail: Exception | None = None

    def __init__(self, app_id: str, app_secret: str, *, event_handler, domain, log_level) -> None:
        self.handler = event_handler
        self.domain = domain
        self.disconnected = False
        self.made.append(self)

    def start(self) -> None:
        import lark_oapi as lark
        from lark_oapi.ws import client as ws_module

        if self.fail is not None:
            raise self.fail
        for payload in self.payloads:
            request = lark.RawRequest()
            request.uri, request.headers = "/", {}
            request.body = json.dumps(payload).encode()
            self.handler.do(request)
        ws_module.loop.run_until_complete(asyncio.sleep(3600))

    async def _disconnect(self) -> None:
        self.disconnected = True


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
async def test_long_connection_delivers_and_stops(fs, monkeypatch) -> None:
    from lark_oapi.ws import client as ws_module

    from prakta_plugin_feishu.events import LongConnection

    monkeypatch.setattr(ws_module, "Client", _FakeWsClient)
    monkeypatch.setattr(_FakeWsClient, "payloads", [fs.events["group_plain"]])
    monkeypatch.setattr(_FakeWsClient, "made", [])
    got: list[dict] = []
    arrived, stop = asyncio.Event(), asyncio.Event()

    async def on_event(payload: dict) -> None:
        got.append(payload)
        arrived.set()

    task = asyncio.create_task(
        LongConnection("cli_test", "s3cret", domain="lark").run(on_event, stop)
    )
    await asyncio.wait_for(arrived.wait(), 10)
    stop.set()
    await asyncio.wait_for(task, 10)
    assert got == [fs.events["group_plain"]]
    [client] = _FakeWsClient.made
    assert client.disconnected and client.domain == "https://open.larksuite.com"


def test_stop_worker_disconnects_when_called_before_its_loop_runs() -> None:
    # Regression for the flaky stop race: shutdown could reach _stop_worker
    # while the worker loop had not entered run_forever yet; the old
    # ``loop.is_running()`` guard skipped _disconnect entirely and only
    # queued loop.stop(), which then won the race with the queued disconnect.
    import threading

    from prakta_plugin_feishu.events import _stop_worker

    loop = asyncio.new_event_loop()
    disconnected = threading.Event()

    class Client:
        async def _disconnect(self) -> None:
            disconnected.set()

    stop_thread = threading.Thread(target=_stop_worker, args=(loop, Client()))
    stop_thread.start()
    loop_thread = threading.Thread(target=loop.run_forever)
    loop_thread.start()
    try:
        assert disconnected.wait(5)
        stop_thread.join(5)
        assert not stop_thread.is_alive()
    finally:
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(5)
        loop.close()


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
async def test_long_connection_failure_is_raised(monkeypatch) -> None:
    from lark_oapi.ws import client as ws_module

    from prakta_plugin_feishu.events import LongConnection

    monkeypatch.setattr(ws_module, "Client", _FakeWsClient)
    monkeypatch.setattr(_FakeWsClient, "fail", ws_module.ClientException(1000040351, "bad app"))

    async def on_event(payload: dict) -> None:
        raise AssertionError("no events")

    with pytest.raises(ws_module.ClientException):
        await asyncio.wait_for(LongConnection("cli_test", "x").run(on_event, asyncio.Event()), 10)
