"""The task routes and the `prakta task` verbs against a real server."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from prakta_sdk import InboundMessage
from tests.server.api.test_control_cli_http import _run_cli, _Sender, _serve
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
    await routing.register_channel("bot", _Sender())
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


async def test_task_verbs(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    container = world["container"]
    await container.routing.owner_dm("main")
    monkeypatch.setenv("PRAKTA_CONVERSATION_ID", "dm-main")
    server, serving = await _serve(container, monkeypatch)
    try:
        code, out, err = await _run_cli(
            capsys, "task", "start", "--title", "Login page", "--prompt", "make it wider", "--json"
        )
        assert code == 0, err
        task = json.loads(out)
        assert (task["title"], task["goal"]) == ("Login page", "make it wider")
        assert (task["bot_id"], task["asked_in"]) == ("main", "dm-main")

        code, out, err = await _run_cli(capsys, "task", "start", "--prompt", "second")
        assert code == 0 and "reported here" in out, err
        code, out, err = await _run_cli(capsys, "task", "list", "--query", "Login")
        assert code == 0, err
        assert out.split("\n")[0].startswith(task["id"]) and "second" not in out
        code, out, err = await _run_cli(capsys, "task", "tell", task["id"], "--text", "and taller")
        assert code == 0, err
        code, out, err = await _run_cli(capsys, "task", "show", task["id"])
        assert code == 0 and "make it wider" in out, err
        code, _, err = await _run_cli(capsys, "task", "show", "task-none")
        assert code == 1 and "not found" in err
    finally:
        server.should_exit = True
        await serving
