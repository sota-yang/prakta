"""等你的事通知到: a channel resolves to the owner's own DM with the bot there."""

from __future__ import annotations

from typing import Any

import pytest

import prakta_sdk as sdk
from tests.server.session_world import FakeChannel
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def test_a_channel_is_unreachable_until_the_owner_writes_to_the_bot(
    world: dict[str, Any],
) -> None:
    http, container = world["http"], world["container"]
    await container.routing.register_channel("bot", FakeChannel("bot"))

    general = (await http.get("/api/settings/general")).json()
    assert_matches("getGeneralSettings", 200, general)
    assert general["notify_choices"] == ["web", "bot"]
    assert general["notify_unreachable"] == ["bot"]

    # Saved before the owner wrote there: no chat yet, resolved when an ask is sent.
    r = await http.put("/api/settings/general", json={"notify_channel": "bot"})
    assert r.status_code == 200, r.text
    assert r.json()["notify_unreachable"] == ["bot"]
    assert await container.asks.notify_target() == {"channel": "bot", "chat_id": ""}

    await container.routing.inbound(
        sdk.InboundMessage(
            channel="bot",
            chat_id="owner-chat",
            sender_id="u-owner",
            is_owner=True,
            text="在吗",
            message_id="m1",
        )
    )
    assert (await http.get("/api/settings/general")).json()["notify_unreachable"] == []

    # Saved once the DM is known: stored with the setting.
    r = await http.put("/api/settings/general", json={"notify_channel": "bot"})
    assert_matches("updateGeneralSettings", 200, r.json())
    assert await container.asks.notify_target() == {"channel": "bot", "chat_id": "owner-chat"}
