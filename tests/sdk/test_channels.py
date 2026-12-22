"""Channel host seam and the outbound delivered-through cursor helper."""

from __future__ import annotations

import pytest

import prakta_sdk as sdk
from prakta_sdk.channels import OutboundExtension, get_host, inbound, set_host


class FakeHost:
    def __init__(self) -> None:
        self.received: list[sdk.InboundMessage] = []
        self.sent: list[sdk.OutboundMessage] = []

    async def inbound(self, msg: sdk.InboundMessage) -> None:
        self.received.append(msg)

    async def send(self, msg: sdk.OutboundMessage) -> str:
        self.sent.append(msg)
        return "mid-1"

    async def settings(self, channel: str) -> dict:
        return {"channel": channel}

    async def secret(self, key: str) -> str:
        return f"secret-{key}"


async def test_set_host_and_inbound_round_trip() -> None:
    host = FakeHost()
    set_host(host)
    try:
        msg = sdk.InboundMessage(
            channel="tg", chat_id="c1", text="hi", message_id="m1", sender_name="Ada"
        )
        await inbound(msg)
        assert host.received == [msg]
        assert get_host() is host

        out = sdk.OutboundMessage(channel="tg", chat_id="c1", text="hello")
        assert await sdk.outbound(out) == "mid-1"
        assert host.sent == [out]
    finally:
        set_host(None)


async def test_inbound_without_host_raises() -> None:
    set_host(None)
    with pytest.raises(RuntimeError, match="no ChannelHost"):
        await inbound(sdk.InboundMessage(channel="x", chat_id="y"))


class _View:
    def __init__(self, ext_state: object = None) -> None:
        self.state = type("S", (), {"ext": {"prakta_outbound": ext_state}})()
        self.records: list[tuple[str, str, object]] = []

    def record(self, extension: str, kind: str, data: object) -> None:
        self.records.append((extension, kind, data))


class _Rec:
    def __init__(self, seq: int) -> None:
        self.seq = seq


class _EchoExtension(OutboundExtension):
    async def messages_for(self, view: object, recorded: object) -> list[sdk.OutboundMessage]:
        return [sdk.OutboundMessage(channel="web", chat_id="c", text=f"at {recorded.seq}")]


async def test_outbound_extension_records_cursor() -> None:
    ext = _EchoExtension()
    view = _View()
    sent: list[sdk.OutboundMessage] = []

    async def send(msg: sdk.OutboundMessage) -> str:
        sent.append(msg)
        return "1"

    await ext.handle_event(view, _Rec(7), send=send)
    assert [m.text for m in sent] == ["at 7"]
    assert view.records == [("prakta_outbound", "delivered", {"through": 7})]

    # The cursor reads from folded state once recorded.
    assert ext.delivered_through_cursor(view) is None  # state was not folded
    folded = _View({"through": 7})
    assert ext.delivered_through_cursor(folded) == 7


async def test_noeta_extension_base_is_an_extension() -> None:
    from noeta import Extension

    from prakta_sdk.noeta_ext import OutboundChannelExtension

    class _Ext(OutboundChannelExtension):
        name = "test_out"

        async def send_message(self, message: sdk.OutboundMessage) -> str:
            return "mid"

    ext = _Ext()
    assert isinstance(ext, Extension)

    class NamedView:
        state = type("S", (), {"ext": {"test_out": {"through": 3}}})()

    assert ext.delivered_through(NamedView()) == 3


async def test_outbound_extension_send_failure_keeps_cursor() -> None:
    ext = _EchoExtension()
    view = _View()

    async def bad_send(msg: sdk.OutboundMessage) -> str:
        raise ConnectionError("network down")

    await ext.handle_event(view, _Rec(9), send=bad_send)
    assert view.records == []  # not acked: no cursor advance


async def test_outbound_cursor_in_a_real_task(tmp_path) -> None:
    """In a noeta task the cursor folds, quiet events record nothing and the
    extension's own records are not handled again (which would recurse)."""
    import noeta
    from noeta import Agent, LocalApp
    from noeta.core.events import ModelReplied
    from noeta.testing import ScriptedProvider, reply

    from prakta_sdk.noeta_ext import OutboundChannelExtension

    sent: list[str] = []

    class _Replies(OutboundChannelExtension):
        name = "test_replies"

        async def messages_for(self, view, recorded):
            if isinstance(recorded.event, ModelReplied):
                text = recorded.event.response.message.text
                return [sdk.OutboundMessage(channel="c", chat_id="1", text=text)]
            return []

        async def send_message(self, message: sdk.OutboundMessage) -> str:
            sent.append(message.text)
            return "m"

    store = noeta.store(f"sqlite:///{tmp_path}/n.db")
    provider = ScriptedProvider([reply("first"), reply("second")])
    app = LocalApp(store, [Agent(name="a", model="scripted", extensions=(_Replies(),))], provider)
    async with app:
        task = await app.client.create("a", task_id="t")
        await app.client.send(task, "one")
        await app.client.wait(task, timeout=10)
        await app.client.send(task, "two")
        await app.client.wait(task, timeout=10)
        log = await app.client.events(task)

    assert sent == ["first", "second"]
    own = [r for r in log if getattr(r.event, "extension", "") == "test_replies"]
    replies = [r.seq for r in log if isinstance(r.event, ModelReplied)]
    assert [r.event.data for r in own] == [{"through": s} for s in replies]
