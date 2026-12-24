"""A Bot starting a plugin's action, over the real application."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from noeta.testing import reply

pytestmark = pytest.mark.asyncio

GREET = reply("", ("demo_card_greet", {"who": "ada"}))


async def until(check: Callable[[], Awaitable[Any]]) -> Any:
    async with asyncio.timeout(20):
        while not (value := await check()):
            await asyncio.sleep(0.02)
    return value


async def _heard(world: dict[str, Any], text: str) -> None:
    async def there() -> bool:
        return any(text in str(request.messages) for request in world["model"].requests)

    await until(there)


async def test_a_bot_starts_an_action(world: dict[str, Any]) -> None:
    http, model = world["http"], world["model"]
    model.steps[:] = [GREET, reply("好。")]
    allow = {"actions": {"greet": "allow"}}
    granted = await http.patch("/api/agents/main/plugins/demo_card", json=allow)
    assert granted.status_code == 200, granted.text
    await http.post("/api/sessions/dm-main/messages", json={"text": "say hello"})
    await _heard(world, "hi ada")


async def test_an_action_the_owner_is_asked_about_first(world: dict[str, Any]) -> None:
    http, model = world["http"], world["model"]
    model.steps[:] = [GREET, reply("等你点头。"), reply("好。")]
    await http.post("/api/sessions/dm-main/messages", json={"text": "say hello"})

    async def asked() -> Any:
        return (await http.get("/api/asks", params={"state": "open"})).json()["items"]

    [ask] = await until(asked)
    await _heard(world, "Your owner has been asked")
    allowed = await http.post(f"/api/asks/{ask['id']}/answer", json={"option_index": 0})
    assert allowed.status_code == 200, allowed.text
    await _heard(world, "hi ada")
