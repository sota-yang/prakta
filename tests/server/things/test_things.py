# ruff: noqa: RUF001
"""Thing closure, derived status and the trace through the facade."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from prakta.live import Live
from prakta.things import Participant, Things
from tests.server.things.conftest import (
    CC,
    CODEX,
    CS,
    MAIN,
    OWNER,
    USER1,
    USER3,
    FakeSource,
)
from tests.spec.contract import assert_matches

REPORT = "重试改成退避，最多 3 次；make check 全过（42 个）"


@dataclass
class Story:
    user1: str
    handback: str
    review_back: str
    thing: str


async def cause(things: Things, session: str, kind: str, ref: str, seq: int, **meta: object) -> str:
    return await things.record_cause(
        session_id=session,
        cause_kind=kind,
        ref=ref,
        task_id=session,
        metadata={"inbox_seq": seq, **meta},
    )


def participants(source: FakeSource) -> None:
    source.add(
        Participant(
            "cs-group", "conversation", CS, "群「relaydesk 用户群」", "Telegram 群", is_group=True
        )
    )
    source.add(Participant("w502", "worker", CC, "fix-502", "relaydesk/fix-502"))
    source.add(Participant("r502", "worker", CODEX, "fix-502", "relaydesk/fix-502", read_only=True))


async def the_502_story(things: Things, source: FakeSource) -> Story:
    """The prototype's 502 story up to the open ask, edges and timelines."""
    participants(source)
    user1 = await cause(things, "cs-group", "channel_message", "tg:g1:m1", 1, text="调用一直报 502")
    source.busy("cs-group", True)
    source.entry("cs-group", 0, USER1, text="调用一直报 502，从中午开始的，帮看下", cause=user1)
    source.entry("cs-group", 0, CS, text="收到，在查了。", visible_in_chat=True, cause=user1)
    source.entry(
        "cs-group",
        1,
        CS,
        "tool",
        cause=user1,
        tools=[{"name": "Bash", "arg": "relaydesk logs --status 502", "result": "1,284 条"}],
    )
    assert await things.list_things() == []  # nothing started yet: no thing

    thing = await things.record_start(
        "w502",
        {"kind": "conversation_turn", "session_id": "cs-group", "call_id": "c1", "text": "修 502"},
    )
    assert thing == f"t{user1}"
    source.busy("w502", True)
    source.entry(
        "cs-group",
        3,
        CS,
        "handoff",
        cause=user1,
        text="修 relaydesk 转发层的 502",
        handoff={"direction": "spawn", "child_session_id": "w502", "child_worker": "cc"},
    )
    source.entry("w502", 3, CS, text="修 relaydesk 转发层的 502")
    source.entry(
        "w502",
        4,
        CC,
        "tool",
        tools=[{"name": "Read", "arg": "relay/forward.py"}, {"name": "Bash", "arg": "make check"}],
    )
    source.entry("w502", 19, CC, text=REPORT)
    source.busy("cs-group", False)

    # Someone else in the group, injected mid-turn: changes no attribution.
    user3 = await cause(things, "cs-group", "channel_message", "tg:g1:m2", 2, mid_turn=True)
    source.entry("cs-group", 5, USER3, text="我这边也是", cause=user1)

    source.busy("w502", False)
    handback = await cause(things, "cs-group", "worker_session", "w502", 3)
    source.busy("cs-group", True)
    source.entry(
        "cs-group",
        20,
        CS,
        "handoff",
        cause=handback,
        text=REPORT,
        handoff={"direction": "child_ended", "child_session_id": "w502", "child_worker": "cc"},
    )
    assert (
        await things.record_start(
            "r502", {"kind": "conversation_turn", "task_id": "cs-group", "call_id": "c2"}
        )
        == thing
    )
    source.busy("r502", True)
    source.entry(
        "cs-group",
        21,
        CS,
        "handoff",
        cause=handback,
        text="看一遍 fix-502 上的改动",
        handoff={"direction": "spawn", "child_session_id": "r502", "child_worker": "codex"},
    )
    source.entry("r502", 22, CODEX, "tool", tools=[{"name": "Bash", "arg": "git diff --stat"}])
    source.entry("r502", 23, CODEX, text="没有要改的，可以合")
    source.busy("r502", False)
    source.busy("cs-group", False)
    review_back = await cause(things, "cs-group", "worker_session", "r502", 4)
    source.busy("cs-group", True)
    source.entry(
        "cs-group",
        24,
        CS,
        "handoff",
        cause=review_back,
        text="没有要改的，可以合",
        handoff={"direction": "child_ended", "child_session_id": "r502", "child_worker": "codex"},
    )
    source.entry(
        "cs-group",
        25,
        CS,
        text="找到原因了，修好在等上线。",
        visible_in_chat=True,
        cause=review_back,
    )
    assert await things.record_ask("a502", session_id="cs-group", kind="conversation") == thing
    source.entry(
        "cs-group",
        26,
        CS,
        "ask",
        cause=review_back,
        ask_id="a502",
        extra={"question": "合并 PR #41 并部署？", "open": True},
    )
    del user3
    return Story(user1, handback, review_back, thing)


async def test_closure_follows_started_and_woken_edges(things: Things, source: FakeSource) -> None:
    story = await the_502_story(things, source)

    thing = await things.get(story.thing)
    assert_matches("getThing", 200, thing)
    assert thing["session_ids"] == ["cs-group", "w502", "r502"]
    assert thing["root_session_id"] == "cs-group"
    assert thing["title"] == "调用一直报 502"
    assert thing["status"] == "waiting"
    assert await things.thing_for("w502", "worker") == story.thing
    assert await things.thing_of_ask("a502") == story.thing

    # The owner's answer wakes a turn that stays in the thing.
    await things.close_ask("a502")
    answer = await cause(things, "cs-group", "ask_answer", "a502", 5)
    source.entry("cs-group", 30, OWNER, text="合并并部署", cause=answer)
    source.entry("cs-group", 31, CS, text="修好了，已经上线。", visible_in_chat=True, cause=answer)
    source.busy("cs-group", False)
    done = await things.get(story.thing)
    assert done["status"] == "done"
    assert done["result"] == "修好了，已经上线。"
    assert done["ended_at"] is not None

    # A plain exchange afterwards in the same chat is no thing and not this one.
    other = await cause(things, "cs-group", "channel_message", "tg:g1:m9", 6)
    source.entry("cs-group", 40, USER1, text="谢谢", cause=other)
    source.entry("cs-group", 40, CS, text="不客气", visible_in_chat=True, cause=other)
    assert [t["id"] for t in await things.list_things()] == [story.thing]
    assert (await things.get(story.thing))["result"] == "修好了，已经上线。"
    listed = {"items": await things.list_things()}
    assert_matches("listThings", 200, listed)


async def test_status_moves_waiting_running_done(things: Things, source: FakeSource) -> None:
    story = await the_502_story(things, source)
    assert (await things.get(story.thing))["status"] == "waiting"

    await things.close_ask("a502")
    source.busy("cs-group", True)  # the answered turn goes on
    assert (await things.get(story.thing))["status"] == "running"

    source.busy("cs-group", False)
    source.busy("w502", True)  # merging in the worker
    assert (await things.get(story.thing))["status"] == "running"

    source.busy("w502", False)
    assert (await things.get(story.thing))["status"] == "done"
    done = await things.done_since(story_start(source))
    assert [d["id"] for d in done] == [story.thing]


def story_start(source: FakeSource):  # type: ignore[no-untyped-def]
    return source.timelines["cs-group"][0].at


async def test_a_busy_conversation_in_another_thing_does_not_run_this_one(
    things: Things, source: FakeSource
) -> None:
    story = await the_502_story(things, source)
    await things.close_ask("a502")
    source.busy("cs-group", False)
    assert (await things.get(story.thing))["status"] == "done"

    # The same conversation now works on a new request.
    await cause(things, "cs-group", "channel_message", "tg:g1:m10", 7)
    source.busy("cs-group", True)
    assert (await things.get(story.thing))["status"] == "done"


async def test_agent_messages_and_owner_workers_make_things(
    things: Things, source: FakeSource
) -> None:
    source.add(Participant("dm-main", "conversation", MAIN, "主 Bot"))
    source.add(Participant("agent-cs-main", "conversation", CS, "主 Bot"))
    root = await cause(things, "dm-main", "owner", "web:m1", 1, text="502 那个修得怎么样了")
    told = await cause(things, "agent-cs-main", "agent_message", "dm-main", 1)
    back = await cause(things, "dm-main", "agent_message", "agent-cs-main", 2, answer=True)
    thing = await things.get(f"t{root}")
    assert thing["session_ids"] == ["dm-main", "agent-cs-main"]
    assert thing["title"] == "502 那个修得怎么样了"
    assert [c.id for c in await things.causes("agent-cs-main")] == [int(told)]
    assert [c.id for c in await things.causes("dm-main")] == [int(root), int(back)]

    # An owner-started worker is started work: a thing of its own from the start.
    source.add(Participant("w-own", "worker", CC, "wip-10"))
    assert await things.record_start("w-own", {"kind": "owner", "text": "加个健康检查"}) == (
        "tw-w-own"
    )
    assert await things.record_ask("ask-own", session_id="w-own", kind="worker") == "tw-w-own"
    own = await things.get("tw-w-own")
    assert own["status"] == "waiting" and own["title"] == "加个健康检查"


async def test_trace_has_lanes_and_handoffs_for_the_502_story(
    things: Things, source: FakeSource
) -> None:
    story = await the_502_story(things, source)

    trace = await things.trace(story.thing)
    assert_matches("getThingTrace", 200, trace)
    lanes = {lane["id"]: lane for lane in trace["lanes"]}
    assert list(lanes) == [
        "person:person:tg:user1",
        "agent:cs",
        "worker:w502",
        "person:person:tg:user3",
        "worker:r502",
        "owner",
    ]
    assert lanes["person:person:tg:user1"]["initial"] == "U"
    assert lanes["worker:w502"]["subtitle"] == "relaydesk/fix-502"
    hands = [
        (s["lane"], s["handoff_to_lane"], s["handoff_label"])
        for s in trace["steps"]
        if s["kind"] == "handoff"
    ]
    assert hands == [
        ("agent:cs", "worker:w502", "起一个去改"),
        ("worker:w502", "agent:cs", "交回"),
        ("agent:cs", "worker:r502", "起一个看一遍"),
        ("worker:r502", "agent:cs", "交回"),
        ("agent:cs", "owner", "等你"),
    ]
    first = trace["steps"][0]
    assert (first["lane"], first["text"]) == (
        "person:person:tg:user1",
        "调用一直报 502，从中午开始的，帮看下",
    )
    assert trace["steps"][1]["text"] == "回群里：「收到，在查了。」"
    tools = [s for s in trace["steps"] if s["kind"] == "tool" and s["lane"] == "worker:w502"]
    assert tools[0]["tools"] == ["Read relay/forward.py", "Bash make check"]
    pending = trace["steps"][-1]
    assert pending == pending | {"lane": "owner", "kind": "ask", "pending": True}
    assert pending["text"] == "合并 PR #41 并部署？"

    chain = await things.chain(story.thing)
    assert [a["name"] for a in chain] == [
        "@user1",
        "relaydesk 客服",
        "Claude Code",
        "@user3",
        "Claude Code",
        "Codex",
        "relaydesk 客服",
        "你",
    ]

    session_trace = await things.session_trace("w502", "worker")
    assert_matches("getSessionTrace", 200, session_trace)
    assert session_trace["thing"]["id"] == story.thing
    assert len(session_trace["raw_entries"]) == sum(len(line) for line in source.timelines.values())


async def test_a_session_outside_any_thing_traces_itself(
    things: Things, source: FakeSource
) -> None:
    source.add(Participant("cs-user2", "conversation", CS, "@user2"))
    user2 = await cause(things, "cs-user2", "channel_message", "tg:q:1", 1)
    source.entry("cs-user2", 0, USER1, text="额度是按天重置的吗？", cause=user2)
    source.entry("cs-user2", 1, CS, text="按天，0 点重置。", visible_in_chat=True, cause=user2)
    trace = await things.session_trace("cs-user2", "conversation")
    assert_matches("getSessionTrace", 200, trace)
    assert trace["trace"]["lanes"] == [] and len(trace["raw_entries"]) == 2
    assert trace["thing"]["result"] == "按天，0 点重置。"
    with pytest.raises(KeyError):
        await things.get("t-missing")


async def test_changes_are_published_on_the_thing_topic(
    things: Things, source: FakeSource, live: Live
) -> None:
    participants(source)
    user1 = await cause(things, "cs-group", "channel_message", "tg:g1:m1", 1)
    async with live.subscribe([f"thing:t{user1}"]) as sub:
        await things.record_start("w502", {"kind": "conversation_turn", "session_id": "cs-group"})
        event = await sub.get(timeout=5)
        assert event.op == "upsert" and event.data["id"] == f"t{user1}"
        assert event.data["session_ids"] == ["cs-group", "w502"]

        source.busy("w502", True)
        changed = await things.refresh("w502", "worker")
        assert [t["status"] for t in changed] == ["running"]
        event = await sub.get(timeout=5)
        assert event.data["status"] == "running"


async def test_positional_turn_causes_default_to_the_conversation(things: Things) -> None:
    cause_id = await things.record_turn_cause("dm-main.2", 3, "owner", "web:m1", text="hi")
    [recorded] = await things.causes("dm-main")
    assert (recorded.id, recorded.task_id, recorded.turn_seq) == (int(cause_id), "dm-main.2", 3)
    with pytest.raises(ValueError):
        await things.record_turn_cause("dm-main.2", 4, "nonsense", "x")
