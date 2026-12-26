# ruff: noqa: RUF001
"""What a conversation did, step by step, through the sessions facade."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from noeta.core.errors import Transient
from noeta.core.types import Thinking, Usage
from noeta.testing import reply

import prakta_sdk as sdk
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with running_world(database_url, tmp_path) as world:
        await start_host(world)
        yield world


async def say(world: World, text: str) -> None:
    await world.routing.owner_message(text, agent_id="main")
    await world.settle()


async def trace_of(world: World, session_id: str = "dm-main") -> dict[str, Any]:
    trace = await world.sessions.trace(session_id)
    assert_matches("getSessionTrace", 200, trace)
    return trace


def under(trace: dict[str, Any], parent: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [s for s in trace["steps"] if s["parent"] == (parent["id"] if parent else None)]


def shape(steps: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(s["kind"], s["name"] or s["text"]) for s in steps]


async def whole(world: World, step: dict[str, Any], session_id: str = "dm-main") -> dict[str, Any]:
    detail = await world.sessions.trace_step(session_id, step["id"])
    assert_matches("getTraceStep", 200, detail)
    return detail


async def test_tools_stand_under_the_call_that_made_them(world: World) -> None:
    long = "x" * 5_000
    thought = reply(
        "看一下",
        ("Bash", {"command": f"echo {long}"}),
        ("Read", {"file_path": "/nowhere/at-all"}),
        usage=Usage(uncached=100, cache_read=900, output=20),
    )
    thought.message.content.insert(0, Thinking(text="先看文件"))
    world.script("main", thought, reply("没有这个文件"))
    await say(world, "看看这个文件")

    trace = await trace_of(world)
    said, first, second = under(trace)
    assert (said["kind"], said["text"], said["actor"]["kind"]) == (
        "message",
        "看看这个文件",
        "owner",
    )
    assert (first["kind"], first["name"], first["text"]) == ("model", "scripted-main", "看一下")
    assert first["tokens"] == {"input": 1000, "cached": 900, "output": 20}
    assert first["seconds"] >= 0 and first["state"] == "done"
    assert second["text"] == "没有这个文件"

    bash, read = under(trace, first)
    assert (bash["name"], bash["state"]) == ("Bash", "done")
    assert (read["name"], read["state"], read["text"]) == ("Read", "failed", "/nowhere/at-all")
    assert under(trace, second) == []
    totals = trace["totals"]
    assert (totals["calls"], totals["tools"], totals["failed"]) == (2, 2, 1)

    # A row carries a line; the step itself everything.
    assert len(bash["text"]) < 300
    detail = await whole(world, bash)
    assert detail["input"]["command"] == f"echo {long}" and long in detail["output"]
    assert (await whole(world, first))["thoughts"] == "先看文件"
    assert (await whole(world, read))["output"]


async def test_a_worker_stands_under_the_call_that_started_it(world: World) -> None:
    world.script(
        "main",
        reply("", ("start_worker", {"brief": "修 502"})),
        reply("在修了"),
        reply("", ("start_worker", {"brief": "再查一下", "by_command": True})),
        reply("也在查了"),
        reply("修好了"),
    )
    await say(world, "修一下 502")
    await say(world, "再查一下")
    first, second = world.started
    emit = world.workers.emit
    arg = {"file_path": "/work/relaydesk/fix-502/relay/forward.py"}
    emit(first, {"type": "thought", "text": "先看转发层"})
    emit(first, {"type": "said", "text": "在看转发层"})
    emit(first, {"type": "tool", "phase": "start", "call_id": "a", "name": "Read", "arg": arg})
    end = {"type": "tool", "phase": "end", "call_id": "a"}
    emit(first, {**end, "result": "没有这个文件", "is_error": True})
    await world.usage.record_worker_usage(
        worker="cc", usage=sdk.Usage(10, 5, cache_read_tokens=90), session_id=first, model="m"
    )
    emit(first, {"type": "ended", "final_text": "改好了"})
    await world.hand_back(first, "改好了")
    await world.settle()

    trace = await trace_of(world)
    tools = [s for s in trace["steps"] if s["kind"] == "tool" and s["name"] == "start_worker"]
    (worker,), (other,) = [under(trace, tool) for tool in tools]
    assert (worker["kind"], worker["session_id"], worker["state"]) == ("worker", first, "done")
    assert (other["kind"], other["session_id"], other["state"]) == ("worker", second, "running")
    assert worker["tokens"] == {"input": 100, "cached": 90, "output": 5}
    assert shape(under(trace, worker)) == [
        ("message", "修 502"),
        ("thought", "先看转发层"),
        ("message", "在看转发层"),
        ("tool", "Read"),
        ("message", "改好了"),
    ]
    (read,) = [s for s in under(trace, worker) if s["kind"] == "tool"]
    assert (read["text"], read["state"]) == ("relay/forward.py", "failed")
    # Its report comes from the Worker, and the totals count it.
    reports = [s for s in under(trace) if s["kind"] == "message" and s["text"] == "改好了"]
    assert [s["actor"]["name"] for s in reports] == ["Claude Code"]
    assert trace["totals"]["tokens"]["input"] >= 100 and trace["totals"]["failed"] == 1

    # A Worker has a trace of its own.
    alone = await trace_of(world, first)
    assert shape(under(alone)) == [("worker", "fix-502")]
    assert under(alone, worker) == under(trace, worker)


async def test_a_tool_that_was_refused_is_a_step_that_failed(world: World) -> None:
    world.script("main", reply("", ("Agent", {"prompt": "查 502"})), reply("那我自己查"))
    await say(world, "为什么 502")
    trace = await trace_of(world)
    first = next(s for s in under(trace) if s["kind"] == "model")
    (tool,) = under(trace, first)
    assert (tool["name"], tool["state"], tool["text"]) == ("Agent", "failed", "查 502")
    assert "Not in Prakta" in (await whole(world, tool))["output"]


async def test_a_call_that_failed_says_why(world: World) -> None:
    world.script("main", RuntimeError("the relay is down"))
    await say(world, "在吗")
    trace = await trace_of(world)
    calls = [s for s in under(trace) if s["kind"] == "model"]
    assert calls and {s["state"] for s in calls} == {"failed"}
    assert calls[-1]["text"] and calls[-1]["tokens"] is None
    assert trace["totals"]["failed"] == len(calls)


async def test_a_call_that_came_back_after_a_retry_has_its_reply(world: World) -> None:
    world.script("main", Transient("529 overloaded"), reply("在"))
    await say(world, "在吗")
    trace = await trace_of(world)
    (call,) = [s for s in under(trace) if s["kind"] == "model"]
    assert (call["state"], call["text"]) == ("done", "在") and call["tokens"]
    (note,) = under(trace, call)
    assert note["kind"] == "note" and "529 overloaded" in note["text"]
    assert (trace["totals"]["calls"], trace["totals"]["failed"]) == (1, 0)


async def test_workers_at_once_each_stand_under_what_started_them(world: World) -> None:
    def start(brief: str) -> tuple[str, dict[str, Any]]:
        return ("start_worker", {"brief": brief, "by_command": True})

    world.script("main", reply("", start("修 502")), reply("在修了"))
    await say(world, "修一下 502")
    tool = {"type": "tool", "phase": "start", "call_id": "a", "name": "Bash", "arg": {}}
    world.workers.emit(world.started[0], tool)
    world.script("main", reply("", start("写测试"), start("写文档")), reply("都在做了"))
    await say(world, "测试和文档也要")

    trace = await trace_of(world)
    tools = [s for s in trace["steps"] if s["kind"] == "tool" and s["name"] == "start_worker"]
    assert [[s["session_id"] for s in under(trace, tool)] for tool in tools] == [
        [one] for one in world.started
    ]


async def test_a_worker_that_vanished_has_nothing_running(world: World) -> None:
    world.script("main", reply("", ("start_worker", {"brief": "修 502"})), reply("在修了"))
    await say(world, "修一下 502")
    (worker,) = world.started
    tool = {"type": "tool", "phase": "start", "call_id": "a", "name": "Bash", "arg": {}}
    world.workers.emit(worker, tool)
    world.workers.sessions[worker].update(state="interrupted", message="its process is gone")

    steps = (await trace_of(world, worker))["steps"]
    assert (steps[0]["state"], steps[0]["text"]) == ("failed", "its process is gone")
    assert steps[0]["seconds"] is not None
    assert "running" not in {s["state"] for s in steps}


async def test_what_a_call_was_sent(world: World) -> None:
    world.script(
        "main",
        reply("", ("Bash", {"command": "echo fourty-two"}), usage=Usage(uncached=700, output=5)),
        reply("是 42", usage=Usage(uncached=90, cache_read=800, output=5)),
    )
    await say(world, "是多少")
    first, second = [s for s in under(await trace_of(world)) if s["kind"] == "model"]

    context = await world.sessions.trace_context("dm-main", second["id"])
    assert_matches("getTraceContext", 200, context)
    assert context["measured"] == 890
    assert context["estimated"] == sum(p["tokens"] for p in context["parts"])
    (result,) = [p for p in context["parts"] if p["kind"] == "results"]
    assert result["name"] == "Bash" and "fourty-two" in result["text"]
    before = await world.sessions.trace_context("dm-main", first["id"])
    assert not [p for p in before["parts"] if p["kind"] in ("results", "replies")]

    said = under(await trace_of(world))[0]
    for step_id in (said["id"], "elsewhere:3"):
        with pytest.raises(KeyError):
            await world.sessions.trace_context("dm-main", step_id)


async def test_a_conversation_that_went_on_in_a_new_task_shows_both(world: World) -> None:
    world.script("main", reply("一"), reply("二"))
    await say(world, "第一句")
    conv = await world.routing.conversation("dm-main")
    await world.host.cancel(conv["current_task_id"], "ended")
    await world.settle()
    await say(world, "第二句")
    trace = await trace_of(world)
    assert [s["text"] for s in under(trace) if s["kind"] in ("message", "model")] == [
        "第一句",
        "一",
        "第二句",
        "二",
    ]
    second = [s for s in under(trace) if s["kind"] == "model"][1]
    context = await world.sessions.trace_context("dm-main", second["id"])
    assert [p["text"] for p in context["parts"] if p["kind"] == "replies"] == ["一"]


async def test_a_question_waits_for_its_answer(world: World) -> None:
    world.script(
        "main", reply("", ("ask_owner", {"question": "合并吗？", "options": []})), reply("好")
    )
    await say(world, "改完了吗")
    (ask,) = [s for s in under(await trace_of(world)) if s["kind"] == "ask"]
    assert (ask["text"], ask["state"]) == ("合并吗？", "running")
    (opened,) = await world.asks.sync()
    await world.asks.answer(opened["id"], "合并")
    await world.settle()
    (ask,) = [s for s in under(await trace_of(world)) if s["kind"] == "ask"]
    assert ask["state"] == "done" and (await whole(world, ask))["output"] == "合并"


async def test_an_unknown_session_or_step_is_none(world: World) -> None:
    await say(world, "在吗")
    with pytest.raises(KeyError):
        await world.sessions.trace("nobody")
    with pytest.raises(KeyError):
        await world.sessions.trace_step("dm-main", "nothing:1")
