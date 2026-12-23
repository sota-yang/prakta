"""The model and strength shown for a chat, a task and a sub-agent are the
ones in the request that is sent."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from noeta.core.types import ModelRequest
from noeta.testing import ScriptedProvider, reply

from prakta.app import Container
from tests import scripted_models
from tests.spec.contract import assert_matches


class Answering(ScriptedProvider):
    """Says ok to everything; :attr:`sent` is what conversations asked for,
    without the calls that name them."""

    async def complete(self, request: ModelRequest, on_delta: Any = None) -> Any:
        self.requests.append(request)
        return self.steps.pop(0) if self.steps else reply("ok")

    @property
    def sent(self) -> list[tuple[str, str | None]]:
        return [(r.model, r.effort) for r in self.requests if r.tools]


class Web:
    """The owner's browser."""

    def __init__(self, http: httpx.AsyncClient, model: Answering) -> None:
        self.http = http
        self.model = model

    async def shown(self, session_id: str) -> tuple[str, str, bool]:
        r = await self.http.get(f"/api/sessions/{session_id}")
        assert_matches("getSession", 200, r.json())
        session = r.json()
        return session["model"], session["effort"], session["model_picked"]

    async def pick(self, session_id: str, **choice: str | None) -> None:
        r = await self.http.patch(f"/api/sessions/{session_id}", json=choice)
        assert r.status_code == 200, r.text

    async def say(self, session_id: str) -> tuple[str, str | None]:
        """Send a message; the model and strength its answer was asked on."""
        before = len(self.model.sent)
        r = await self.http.post(f"/api/sessions/{session_id}/messages", json={"text": "hi"})
        assert r.status_code < 300, r.text
        return await self.sent(before)

    async def sent(self, index: int) -> tuple[str, str | None]:
        async with asyncio.timeout(20):
            while len(self.model.sent) <= index:
                await asyncio.sleep(0.02)
        return self.model.sent[index]


@pytest.fixture
async def web(container: Container) -> AsyncIterator[Web]:
    model = Answering()
    await scripted_models.connect(container.models, model, "small", "big", "other")
    transport = httpx.ASGITransport(app=container.api.create_app())
    headers = {"Authorization": f"Bearer {await container.auth.token()}"}
    async with httpx.AsyncClient(
        transport=transport, base_url="http://prakta", headers=headers
    ) as http:
        yield Web(http, model)


async def main_chat(web: Web) -> str:
    agents = (await web.http.get("/api/agents")).json()["items"]
    return next(a["dm_session_id"] for a in agents if a["id"] == "main")


async def test_setting_then_bot_then_task(web: Web) -> None:
    chat = await main_chat(web)
    assert await web.shown(chat) == ("small", "medium", False)
    assert await web.say(chat) == ("small", "medium")

    # The default changes: everything that picked nothing follows.
    r = await web.http.put("/api/models/default", json={"model": "big", "effort": "high"})
    assert r.status_code == 200, r.text
    assert await web.shown(chat) == ("big", "high", False)
    assert await web.say(chat) == ("big", "high")

    # Picking in the main chat changes the Bot, and with it a new task.
    await web.pick(chat, model="other", effort="max")
    assert await web.say(chat) == ("other", "max")
    [bot] = [a for a in (await web.http.get("/api/agents")).json()["items"] if a["id"] == "main"]
    assert (bot["model"], bot["effort"], bot["model_picked"]) == ("other", "max", True)
    count = len(web.model.sent)
    r = await web.http.post(
        "/api/sessions",
        json={"kind": "conversation", "task": True, "agent_id": "main", "prompt": "do it"},
    )
    follows = r.json()["id"]
    assert await web.sent(count) == ("other", "max")
    assert await web.shown(follows) == ("other", "max", False)

    # A task's own choice stays with it.
    count = len(web.model.sent)
    small = {"model": "small", "effort": "low"}
    r = await web.http.post(
        "/api/sessions",
        json={
            "kind": "conversation",
            "task": True,
            "agent_id": "main",
            "prompt": "and this",
            **small,
        },
    )
    own = r.json()["id"]
    assert await web.sent(count) == ("small", "low")
    await web.pick(own, effort="xhigh")
    assert await web.shown(own) == ("small", "xhigh", True)
    assert await web.say(own) == ("small", "xhigh")
    assert await web.say(chat) == ("other", "max")

    # Nothing picked again: back to what stands above.
    await web.pick(own, model=None, effort=None)
    assert await web.say(own) == ("other", "max")
    await web.pick(chat, model=None, effort=None)
    assert await web.say(own) == ("big", "high")
    assert await web.shown(chat) == ("big", "high", False)


async def test_a_sub_agent_runs_on_the_choice_of_its_task(web: Web) -> None:
    delegate = {"description": "look", "prompt": "go", "subagent_type": "general-purpose"}
    web.model.steps.append(reply("", ("Agent", delegate)))
    r = await web.http.post(
        "/api/sessions",
        json={
            "kind": "conversation",
            "task": True,
            "prompt": "do it",
            "model": "big",
            "effort": "max",
        },
    )
    assert r.status_code < 300, r.text
    assert [await web.sent(i) for i in range(3)] == [("big", "max")] * 3
    offered = [{t.name for t in r.tools} for r in web.model.requests if r.tools]
    # A sub-agent starts none of its own.
    assert {"Agent" in names for names in offered[:3]} == {True, False}


async def test_an_unknown_model_or_strength_is_refused(web: Web) -> None:
    chat = await main_chat(web)
    for choice in ({"model": "nowhere"}, {"effort": "turbo"}, {"effort": "ultra"}):
        r = await web.http.patch(f"/api/sessions/{chat}", json=choice)
        assert r.status_code == 422, r.text
        r = await web.http.post(
            "/api/sessions", json={"kind": "conversation", "task": True, "prompt": "x", **choice}
        )
        assert r.status_code == 422, r.text
