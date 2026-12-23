"""A Bot's life over the API: made, paused, copied, and what is left of it and
who goes on with its work once it is deleted."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from prakta_sdk import InboundMessage
from tests.server.api.test_control_cli_http import _Sender
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


def said(text: str, message_id: str) -> InboundMessage:
    return InboundMessage(
        channel="bot",
        chat_id="g1",
        chat_kind="group",
        sender_id="u1",
        sender_name="user1",
        text=text,
        message_id=message_id,
        mentions_bot=True,
    )


async def test_a_bots_life(world: dict[str, Any]) -> None:
    http = world["http"]
    made = await http.post("/api/agents", json={"name": "客服", "persona": "Be brief."})
    assert made.status_code == 201, made.text
    assert_matches("createAgent", 201, made.json())
    assert made.json()["id"] == "bot"
    bot = "/api/agents/bot"

    paused = await http.patch(bot, json={"paused": True})
    assert_matches("updateAgent", 200, paused.json())
    assert paused.json()["paused"] is True
    tree = (await http.get("/api/tree")).json()
    assert [a["agent"]["paused"] for a in tree["agents"]] == [False, True]
    assert (await http.patch(bot, json={"paused": "yes"})).status_code == 422
    assert (await http.patch("/api/agents/main", json={"paused": True})).status_code == 422

    copy = await http.post(f"{bot}/copy", json={})
    assert copy.status_code == 201, copy.text
    assert_matches("copyAgent", 201, copy.json())
    assert (copy.json()["id"], copy.json()["name"]) == ("bot-2", "客服 2")
    assert copy.json()["paused"] is False

    assert (await http.delete("/api/agents/main")).status_code == 422
    assert (await http.delete("/api/agents/nobody")).status_code == 404
    assert (await http.delete("/api/agents/bot-2")).status_code == 204


async def test_what_is_left_of_a_deleted_bot(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    routing = container.routing
    await http.post("/api/agents", json={"name": "cs", "id": "cs"})
    await routing.register_channel("bot", _Sender())
    binding = await routing.create_binding(
        {"channel": "bot", "chat_id": "g1", "agent_id": "cs", "wake_mode": "all"}
    )
    await http.patch("/api/agents/cs", json={"paused": True})
    await routing.inbound(said("有人吗", "m1"))
    [chat] = [c for c in await routing.conversations() if c["place_kind"] == "chat"]
    assert (chat["agent_id"], chat["current_task_id"]) == ("cs", "")
    rule = await container.schedules.create(
        {"agent_id": "cs", "cron": "0 9 * * *", "message": "汇总", "title": "汇总"}
    )
    task = (await http.post("/api/tasks", json={"prompt": "改登录页", "bot_id": "cs"})).json()
    await container.plugins.grants.set_mode("cs", "demo_card", "greet", "off")
    copied = (await http.post("/api/agents/cs/copy", json={})).json()["id"]
    assert container.plugins.grants.mode(copied, "demo_card", "greet", "ask") == "off"

    gone = await http.delete("/api/agents/cs")
    assert gone.status_code == 204, gone.text
    assert (await routing.get_binding(binding["id"]))["agent_id"] == "main"
    assert (await http.get(f"/api/tasks/{task['id']}")).json()["bot_id"] in ("main", "cs")
    with pytest.raises(KeyError):
        await container.schedules.get(rule["id"])
    assert container.plugins.grants.mode("cs", "demo_card", "greet", "ask") == "ask"
    session = (await http.get(f"/api/sessions/{chat['id']}")).json()
    assert session["actor"]["name"] == "cs"
    refused = await http.post(f"/api/sessions/{chat['id']}/messages", json={"text": "在吗"})
    assert refused.status_code == 422 and "gone" in refused.text
    tree = (await http.get("/api/tree")).json()
    assert [a["agent"]["id"] for a in tree["agents"]] == ["main", copied]

    await routing.inbound(said("还有人吗", "m2"))
    async with asyncio.timeout(10):
        while not [
            c
            for c in await routing.conversations()
            if c["agent_id"] == "main" and c["place_kind"] == "chat"
        ]:
            await asyncio.sleep(0.02)
