"""POST /api/sessions with task:true opens an independent web task."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.asyncio


async def test_task_flag_creates_distinct_titled_sessions(world: dict[str, Any]) -> None:
    http = world["http"]

    r = await http.post(
        "/api/sessions",
        json={
            "kind": "conversation",
            "agent_id": "main",
            "prompt": "第一个任务\n第二行",
            "task": True,
        },
    )
    assert r.status_code == 201, r.text
    first = r.json()["id"]
    assert first.startswith("task-main-")

    r = await http.post(
        "/api/sessions",
        json={"kind": "conversation", "agent_id": "main", "prompt": "第二个任务", "task": True},
    )
    assert r.status_code == 201, r.text
    second = r.json()["id"]
    assert second != first

    r = await http.get(f"/api/sessions/{first}")
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "第一个任务"

    listed = await http.get("/api/sessions", params={"kind": "conversation"})
    assert listed.status_code == 200, listed.text
    ids = {s["id"] for s in listed.json()["items"]}
    assert first in ids and second in ids

    # Without the flag the call still lands in the permanent owner DM.
    r = await http.post(
        "/api/sessions",
        json={"kind": "conversation", "agent_id": "main", "prompt": "DM 消息"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["id"] == "dm-main"
