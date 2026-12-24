"""What the owner token, and so a Bot's command line, may not do."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.asyncio


async def test_only_the_signed_in_owner_grants_and_approves(world: dict[str, Any]) -> None:
    browser, container = world["http"], world["container"]
    asks = container.asks
    applied: list[dict[str, Any]] = []

    async def apply(spec: dict[str, Any]) -> str:
        applied.append(spec)
        return "done"

    asks.register_action_applier("post_letter", apply)
    approval = await asks.create_action_ask(
        action="post_letter",
        spec={"to": "ada"},
        session_id="dm-main",
        title="Post a letter",
        question="Post it?",
    )
    skill = {"title": "refunds", "description": "How refunds work", "text": "Ask first."}
    assert (await browser.post("/api/skills", json=skill)).status_code == 201
    person_only = [
        ("PATCH", "/api/agents/main/plugins/demo_card", {"on": False}),
        ("PATCH", "/api/agents/main/skills/shared:refunds", {"on": False}),
        (
            "POST",
            "/api/actions/demo_card.greet/run",
            {"input": {"who": "ada"}, "session_id": "dm-main"},
        ),
        ("POST", f"/api/asks/{approval}/answer", {"option_index": 0}),
    ]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=container.api.create_app()),
        base_url="http://prakta",
        headers={"Authorization": f"Bearer {await container.auth.token()}"},
    ) as command_line:
        assert (await command_line.get("/api/agents/main/plugins")).status_code == 200
        for method, path, body in person_only:
            refused = await command_line.request(method, path, json=body)
            assert refused.status_code == 403, f"{path}: {refused.text}"
            assert refused.json()["error"]["code"] == "forbidden"
    assert not applied

    for method, path, body in person_only:
        done = await browser.request(method, path, json=body)
        assert done.status_code == 200, f"{path}: {done.text}"
    assert applied == [{"to": "ada"}]
