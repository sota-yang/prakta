# ruff: noqa: RUF001
"""Skills over the API: written by the owner, switched for one Bot, deleted."""

from __future__ import annotations

from typing import Any

import pytest

from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def test_a_skills_life(world: dict[str, Any]) -> None:
    http, c = world["http"], world["container"]
    await c.agents.create_agent("cs", name="客服")
    made = await http.post(
        "/api/skills",
        json={"title": "退款", "description": "有人要退款时用：\n先看这里", "text": "1. 查订单"},
    )
    assert made.status_code == 201, made.text
    assert_matches("createSkill", 201, made.json())
    skill = made.json()
    assert (skill["id"], skill["title"], skill["author"]) == ("shared:skill", "退款", "owner")
    assert skill["description"] == "有人要退款时用： 先看这里"
    assert skill["used_by"] == skill["available_to"] == ["main", "cs"]
    again = await http.post("/api/skills", json={"title": "退货", "description": "x"})
    assert again.json()["id"] == "shared:skill-2"

    off = await http.patch("/api/agents/cs/skills/shared:skill", json={"on": False})
    assert_matches("updateAgentSkill", 200, off.json())
    assert off.json()["used_by"] == ["main"]
    assert c.plugins.grants.skills_off("cs") == {"skill"}
    on = await http.patch("/api/agents/cs/skills/shared:skill", json={"on": True})
    assert on.json()["used_by"] == ["main", "cs"]
    assert (
        await http.patch("/api/agents/cs/skills/shared:skill", json={"on": 1})
    ).status_code == 422
    assert (
        await http.patch("/api/agents/cs/skills/shared:none", json={"on": True})
    ).status_code == 404

    assert (await http.delete("/api/skills/shared:skill")).status_code == 204
    assert (await http.get("/api/skills/shared:skill")).status_code == 404
    assert not (c.agents.data_dir / "skills" / "skill").exists()


async def test_a_bots_own_skill_is_only_for_it(world: dict[str, Any]) -> None:
    http, c = world["http"], world["container"]
    await c.agents.create_agent("cs", name="客服")
    await c.agents.write_file("agents/cs/skills/refund/SKILL.md", "# 退款\n\n先查订单\n")
    listed = {s["id"]: s for s in (await http.get("/api/skills")).json()["items"]}
    own = listed["cs:refund"]
    assert (own["author"], own["available_to"], own["used_by"]) == ("bot", ["cs"], ["cs"])
    assert listed["shared:prakta-conversations"]["author"] == "prakta"
    refused = await http.patch("/api/agents/main/skills/cs:refund", json={"on": True})
    assert refused.status_code == 422

    assert (await http.delete("/api/skills/cs:refund")).status_code == 204
    history = await c.agents.history("agents/cs/skills/refund/SKILL.md")
    assert history[0].message == "Delete agents/cs/skills/refund"


async def test_a_plugins_skill_goes_with_the_plugin(world: dict[str, Any]) -> None:
    http, c = world["http"], world["container"]
    await c.agents.create_agent("cs", name="客服")
    skill = "plugin:demo_card:demo-guide"
    off = await http.patch(f"/api/agents/cs/skills/{skill}", json={"on": False})
    assert off.json()["used_by"] == ["main"]
    assert c.plugins.grants.skills_off("cs") == {"demo_card:demo-guide"}
    await http.patch("/api/agents/main/plugins/demo_card", json={"on": False})
    without = (await http.get(f"/api/skills/{skill}")).json()
    assert (without["available_to"], without["used_by"]) == (["cs"], [])
    assert (await http.delete(f"/api/skills/{skill}")).status_code == 409
