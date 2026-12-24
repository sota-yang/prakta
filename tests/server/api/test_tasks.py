"""The task routes and the `prakta task` verbs against a real server."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from prakta_sdk import InboundMessage
from tests.server.api.conftest import Sender
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def test_a_task_over_the_api(world: dict[str, Any]) -> None:
    http = world["http"]
    made = await http.post(
        "/api/tasks",
        json={
            "prompt": "look into it\nmore",
            "title": "look",
            "bot_id": "main",
            "model": "scripted-model",
        },
    )
    assert made.status_code == 201, made.text
    assert_matches("openTask", 201, made.json())
    task_id = made.json()["id"]
    assert (made.json()["title"], made.json()["seen"]) == ("look", True)

    listed = await http.get("/api/tasks", params={"q": "look", "bot_id": "main", "limit": 5})
    assert_matches("listTasks", 200, listed.json())
    assert [t["id"] for t in listed.json()["items"]] == [task_id]
    one = await http.get(f"/api/tasks/{task_id}")
    assert_matches("getTask", 200, one.json())
    changed = await http.patch(
        f"/api/tasks/{task_id}", json={"title": "new", "pinned": True, "archived": True}
    )
    assert_matches("updateTask", 200, changed.json())
    assert (changed.json()["title"], changed.json()["archived"]) == ("new", True)
    assert (await http.get(f"/api/sessions/{task_id}")).json()["title"] == "new"

    async def idle() -> bool:
        return (await http.get(f"/api/tasks/{task_id}")).json()["state"] == "done"

    async with asyncio.timeout(10):
        while not await idle():
            await asyncio.sleep(0.02)
    assert (await http.post(f"/api/tasks/{task_id}/stop")).status_code == 409
    assert (await http.post("/api/tasks/task-none/stop")).status_code == 404

    for body in (
        {},
        {"prompt": " "},
        {"prompt": "x", "model": "none"},
        {"prompt": "x", "effort": "most"},
        {"prompt": "x", "bot_id": "nobody"},
        {"prompt": "x", "asked_in": "dm-nobody"},
    ):
        refused = await http.post("/api/tasks", json=body)
        assert refused.status_code in (400, 422), (body, refused.text)
    assert (await http.post("/api/tasks", json={"prompt": "x", "project_id": "no"})).is_error
    assert (await http.get("/api/tasks", params={"state": "odd"})).status_code == 422
    assert (await http.get("/api/tasks/task-none")).status_code == 404
    assert (await http.patch("/api/tasks/task-none", json={"seen": True})).status_code == 404
    refused = await http.patch(f"/api/tasks/{task_id}", json={"pinned": "yes"})
    assert refused.status_code == 422


async def test_a_published_task_says_which_model_was_picked(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, live = world["http"], world["container"].live
    said: list[dict[str, Any]] = []
    publish = live.publish_now

    async def listen(topic: str, op: str, data: Any) -> None:
        if topic == "sessions":
            said.append(data["session"])
        await publish(topic, op, data)

    monkeypatch.setattr(live, "publish_now", listen)
    made = await http.post("/api/tasks", json={"prompt": "look", "model": "scripted-model"})
    async with asyncio.timeout(10):
        while not (mine := [s for s in said if s["id"] == made.json()["id"]]):
            await asyncio.sleep(0.02)
    assert {(s["model"], s["model_picked"]) for s in mine} == {("scripted-model", True)}


async def test_a_chat_with_others_cannot_open_one_directly(world: dict[str, Any]) -> None:
    routing = world["container"].routing
    await routing.register_channel("bot", Sender())
    await routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "main"})
    await routing.inbound(
        InboundMessage(
            channel="bot",
            chat_id="g1",
            chat_kind="group",
            sender_id="u-user1",
            sender_name="user1",
            text="hello all",
            message_id="g1-m1",
        )
    )
    [chat] = [c["id"] for c in await routing.conversations() if c["place_kind"] == "chat"]
    refused = await world["http"].post("/api/tasks", json={"prompt": "x", "asked_in": chat})
    assert refused.status_code == 422 and "owner has to agree" in refused.text
