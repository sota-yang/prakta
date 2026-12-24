# ruff: noqa: RUF001
"""Stopping an agent conversation's turn through the HTTP route."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from noeta.core.types import Delta
from noeta.testing import reply

from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


async def until(check: Any, timeout: float = 15.0) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        value = await check()
        if value:
            return value
        if loop.time() > deadline:
            raise TimeoutError("condition not met")
        await asyncio.sleep(0.05)


async def test_stop_ends_a_running_conversation_turn(world: dict[str, Any]) -> None:
    http = world["http"]
    streamed = asyncio.Event()
    calls: list[int] = []

    async def endless(request: Any, on_delta: Any = None) -> Any:
        calls.append(1)
        if len(calls) > 1:
            return reply("好，换个话题。")
        on_delta(Delta(kind="text", text="第一句"))
        streamed.set()
        await asyncio.Event().wait()
        raise AssertionError("never answered")

    world["model"].complete = endless
    sent = await http.post("/api/sessions/dm-main/messages", json={"text": "写首很长的诗"})
    assert sent.status_code == 201, sent.text
    await asyncio.wait_for(streamed.wait(), 15)

    async def status() -> str:
        return (await http.get("/api/sessions/dm-main")).json()["status"]

    async def idle() -> bool:
        return await status() == "idle"

    assert await status() == "running"
    stopped = await http.post("/api/sessions/dm-main/stop")
    assert stopped.status_code == 200, stopped.text
    assert_matches("stopSession", 200, stopped.json())

    await until(idle)
    entries = (await http.get("/api/sessions/dm-main/entries")).json()["items"]
    assert [(e["kind"], e["text"]) for e in entries][-2:] == [
        ("message", "第一句"),
        ("note", "已停止"),
    ]
    again = await http.post("/api/sessions/dm-main/stop")
    assert again.status_code == 409

    # The conversation goes on with the next message.
    await http.post("/api/sessions/dm-main/messages", json={"text": "算了"})

    async def replied() -> bool:
        items = (await http.get("/api/sessions/dm-main/entries")).json()["items"]
        return items[-1]["text"] == "好，换个话题。"

    await until(replied)


async def test_stop_ends_the_sub_agents_a_bot_waits_for(world: dict[str, Any]) -> None:
    http = world["http"]
    looking = asyncio.Event()
    calls: list[str] = []

    async def complete(request: Any, on_delta: Any = None) -> Any:
        said = "\n".join(m.text for m in request.messages)
        mine = "LOOK CLOSELY" in said and "请看" not in said
        calls.append("sub-agent" if mine else "bot")
        if mine:
            looking.set()
            await asyncio.Event().wait()
        if calls.count("bot") > 1:
            return reply("在等它。")
        look = {"description": "look", "prompt": "LOOK CLOSELY"}
        return reply("", ("Agent", {**look, "subagent_type": "general-purpose"}))

    world["model"].complete = complete
    await http.post("/api/sessions/dm-main/messages", json={"text": "请看"})
    await asyncio.wait_for(looking.wait(), 15)

    async def session() -> dict[str, Any]:
        return (await http.get("/api/sessions/dm-main")).json()

    async def waits() -> bool:
        return (await session())["now"] == "等待 1 个子 Agent"

    # The Bot said its last word; the conversation goes on by itself.
    await until(waits)
    assert (await session())["status"] == "running"
    stopped = await http.post("/api/sessions/dm-main/stop")
    assert stopped.status_code == 200, stopped.text
    assert (await session())["status"] == "idle"
    said = len(calls)
    await asyncio.sleep(0.5)
    assert ((await session())["status"], len(calls)) == ("idle", said)
