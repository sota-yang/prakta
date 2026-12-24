"""Starting a Worker over the API for a conversation."""

from __future__ import annotations

from typing import Any

from prakta_sdk import InboundMessage
from tests.server.api.conftest import Sender


async def test_whose_worker_it_is(
    world: dict[str, Any],
) -> None:
    container = world["container"]
    project = await container.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    )
    await container.routing.owner_dm("main")
    await container.routing.register_channel("bot", Sender())
    await container.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "main"})
    # Not addressed to the bot: the group conversation exists without a turn.
    await container.routing.inbound(
        InboundMessage(
            channel="bot",
            chat_id="g1",
            chat_kind="group",
            sender_id="u-user1",
            sender_name="user1",
            text="大家好",
            message_id="g1-m1",
        )
    )
    group = next(c for c in await container.routing.conversations() if c["place_kind"] == "chat")
    http = world["http"]
    payload = {
        "kind": "worker",
        "worker": "scripted",
        "prompt": "attach me",
        "project_id": project["id"],
        "branch": {"mode": "existing", "name": "main"},
        "read_only": True,
    }

    # An outsider conversation is refused: no Worker is started from there.
    for conversation_id in ("", "   ", "dm-does-not-exist", group["id"]):
        response = await http.post(
            "/api/sessions", json={**payload, "conversation_id": conversation_id}
        )
        assert response.status_code == 422, response.text
        assert world["worker"].runs == []

    response = await http.post(
        "/api/sessions",
        json={"kind": "conversation", "prompt": "x", "conversation_id": "dm-main"},
    )
    assert response.status_code == 422, response.text

    # A main chat opens a task for work; Workers are started in there.
    response = await http.post("/api/sessions", json={**payload, "conversation_id": "dm-main"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "needs_task"

    # A continuation segment id is stored as its conversation's own id.
    task_id = (await container.routing.open_task("main", "attach"))["id"]
    response = await http.post("/api/sessions", json={**payload, "conversation_id": f"{task_id}.2"})
    assert response.status_code == 201, response.text
    session = response.json()
    assert session["parent_session_id"] == task_id
    raw = await container.workers.get_session(session["id"])
    assert raw["conversation_id"] == task_id
    await http.post(f"/api/sessions/{session['id']}/stop")
