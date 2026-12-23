"""The memory routes against a real server."""

from __future__ import annotations

from typing import Any

import pytest

from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def test_memories_over_the_api(world: dict[str, Any]) -> None:
    http = world["http"]
    where = "/api/agents/main/memories"
    made = await http.post(where, json={"text": "只喝绿茶。", "title": "茶", "folder": "习惯"})
    assert made.status_code == 201, made.text
    assert_matches("createMemory", 201, made.json())
    memory = f"{where}/{made.json()['file']}"
    listed = (await http.get(where, params={"q": "绿茶"})).json()
    assert_matches("listMemories", 200, listed)
    assert [(m["title"], m["match"]) for m in listed["items"]] == [("茶", "只喝绿茶。")]
    detail = await http.patch(memory, json={"text": "只喝红茶。"})
    assert_matches("updateMemory", 200, detail.json())
    assert (await http.get(memory)).json()["text"] == "只喝红茶。"

    await world["container"].routing.owner_dm("main")
    used = await http.get("/api/sessions/dm-main/memories")
    assert_matches("listSessionMemories", 200, used.json())

    for response, status in (
        (await http.get("/api/agents/nobody/memories"), 404),
        (await http.get(f"{where}/none.md"), 404),
        (await http.post(where, json={"text": " "}), 422),
        (await http.post(where, json={}), 422),
        (await http.post(f"{memory}/keep"), 422),
        (await http.post("/api/agents/main/forgotten-memories", json={"files": "x"}), 422),
    ):
        assert response.status_code == status, response.text
    gone = await http.post("/api/agents/main/forgotten-memories", json={"files": ["none.md"]})
    assert gone.json() == {"forgotten": 0}
    assert (await http.delete(memory)).status_code == 204
    assert (await http.get(memory)).status_code == 404
