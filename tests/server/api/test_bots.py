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


class Kept(_Sender):
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, msg: Any) -> str:
        self.sent.append(msg)
        return f"out-{len(self.sent)}"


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


async def test_deleting_the_fallback_bot_hands_its_place_to_the_main_one(
    world: dict[str, Any],
) -> None:
    http, container = world["http"], world["container"]
    await http.post("/api/agents", json={"name": "cs", "id": "cs"})
    assert (await http.put("/api/settings/general", json={"fallback_agent": "cs"})).is_success
    assert container.routing.fallback_agent == "cs"

    assert (await http.delete("/api/agents/cs")).status_code == 204
    assert container.routing.fallback_agent == "main"
    assert (await http.get("/api/settings/general")).json()["fallback_agent"] in ("", "main")

    await http.put("/api/settings/general", json={"fallback_agent": ""})
    assert container.routing.fallback_agent == "main"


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


async def test_chats_over_the_api(world: dict[str, Any]) -> None:
    http, routing = world["http"], world["container"].routing
    sender = Kept()
    await routing.register_channel("bot", sender)
    await routing.create_binding(
        {"channel": "bot", "chat_id": "g1", "agent_id": "main", "wake_mode": "all"}
    )
    await routing.inbound(said("怎么换密钥", "m1"))
    overview = await http.get("/api/agents/main/chats")
    assert_matches("getChats", 200, overview.json())
    assert overview.json()["people"] == 1
    people = await http.get("/api/agents/main/chats/people", params={"q": "密钥", "limit": 5})
    assert_matches("listChatPeople", 200, people.json())
    [person] = people.json()["items"]
    chat = f"/api/sessions/{person['session_id']}"
    assert (await http.post(f"{chat}/posts", json={"text": "在后台换"})).status_code == 204
    fixed = await http.post(f"{chat}/corrections", json={"right": "在「密钥」里换", "send": True})
    assert fixed.status_code == 201, fixed.text
    assert_matches("correctAnswer", 201, fixed.json())
    assert [m.text for m in sender.sent if m.text != "ok"] == ["在后台换", "在「密钥」里换"]

    for response, status in (
        (await http.get("/api/agents/nobody/chats"), 404),
        (await http.get("/api/agents/nobody/chats/people"), 404),
        (await http.get("/api/agents/main/chats/people", params={"limit": 0}), 400),
        (await http.get("/api/agents/main/chats/people", params={"cursor": "x"}), 422),
        (await http.delete("/api/missed-answers/7"), 404),
        (await http.delete("/api/missed-answers/x"), 404),
        (await http.post(f"{chat}/posts", json={"text": " "}), 422),
        (await http.post(f"{chat}/corrections", json={"right": "x", "send": "y"}), 422),
        (await http.post(f"{chat}/corrections", json={"right": " "}), 422),
        (await http.post("/api/sessions/none/posts", json={"text": "x"}), 404),
    ):
        assert response.status_code == status, response.text
