# ruff: noqa: RUF001
"""Sessions through the facade on a real noeta transcript, worker events,
things and asks, every shape checked against the API contract."""

from __future__ import annotations

import asyncio
import pkgutil
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import msgspec
import pytest
from noeta.core.types import Delta, Thinking
from noeta.testing import reply

from prakta.agents import AgentInfo
from prakta.live import LiveEvent
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import API_URI, assert_matches, validate

_agent_rows = pkgutil.resolve_name("prakta.sessions.facade._agent_rows")

QUESTION = {
    "question": "合并 PR #41 并部署？",
    "header": "部署",
    "options": [
        {"label": "合并并部署", "description": "合并后部署，relay 会断 20 秒"},
        {"label": "先不合", "description": "分支留着"},
    ],
}
BRIEF = "修 relaydesk 转发层的 502：重试改成退避，开 PR。"
REPORT = [
    {"label": "做了", "text": "重试改成退避，最多 3 次"},
    {"label": "验过", "text": "make check 全过（42 个）"},
]


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with running_world(database_url, tmp_path) as world:
        await world.asks.start()
        yield world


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


async def group_conversation(world: World) -> str:
    [conv] = [c for c in await world.routing.conversations() if c["place_kind"] == "chat"]
    return str(conv["id"])


async def run_worker(world: World, session_id: str) -> None:
    """What the worker does in its branch, as unified events."""
    emit = world.workers.emit
    emit(session_id, {"type": "said", "text": "先看转发层是怎么重试的。"})
    emit(
        session_id,
        {
            "type": "tool",
            "phase": "start",
            "call_id": "t1",
            "name": "Read",
            "arg": {"file_path": "relay/forward.py"},
        },
    )
    emit(session_id, {"type": "tool", "phase": "end", "call_id": "t1", "result": "214 行"})
    emit(
        session_id,
        {
            "type": "tool",
            "phase": "start",
            "call_id": "t2",
            "name": "Bash",
            "arg": {"command": "make check"},
        },
    )
    emit(session_id, {"type": "tool", "phase": "end", "call_id": "t2", "result": "42 passed"})
    emit(session_id, {"type": "usage", "input_tokens": 10, "output_tokens": 5, "model": "m"})


async def the_502_story(world: World) -> tuple[str, str, dict[str, Any]]:
    """Channel message -> turn -> worker -> hand-back turn -> ask (open)."""
    world.script(
        "cs",
        reply("收到，在查了。", ("Bash", {"command": "echo 1284 upstream timeouts"})),
        reply("", ("Bash", {"command": "echo retry 0ms"})),
        reply("", ("start_worker", {"brief": BRIEF, "worker": "cc"})),
        reply("找到原因了，在修。"),
        reply("", ("ask_owner", QUESTION)),
        reply("等主人定。"),
        reply("", ("post_to_chat", {"text": "修好了，已经上线，再有问题叫我。"})),
        reply("合了，已部署。"),
    )
    await start_host(world)
    await world.sessions.start()
    await world.group_message("调用一直报 502，从中午开始的，帮看下", "m1")
    await world.settle()
    conv = await group_conversation(world)
    [worker] = world.started
    await run_worker(world, worker)
    thing_id = await world.things.thing_for(worker, "worker")
    assert (await world.things.get(thing_id))["status"] == "running"  # the worker runs

    world.workers.set(worker, report=REPORT)
    world.workers.emit(worker, {"type": "ended", "final_text": ""})
    await world.hand_back(
        worker,
        f"Claude Code（fix-502）已完成。\n\n**做了**：重试改成退避。\n## 验过\n"
        f"make check 全过。\n\n（Worker 对话 {worker}）",
    )
    await world.settle()
    [ask] = await world.asks.sync()
    return conv, worker, ask


async def test_a_conversation_timeline_normalises(world: World) -> None:
    conv, worker, ask = await the_502_story(world)

    page = await world.sessions.entry_page(conv)
    assert_matches("listSessionEntries", 200, page)
    entries = page["items"]
    kinds = [(e["kind"], e["speaker"]["kind"]) for e in entries]
    assert kinds == [
        ("message", "person"),
        ("message", "agent"),
        ("tool", "agent"),
        ("handoff", "agent"),
        ("message", "agent"),
        ("handoff", "agent"),
        ("ask", "agent"),
        ("message", "agent"),
    ]
    person, posted, card, spawn, said, back, asked, waiting = entries
    # Its people saw every message; none is folded as a remark.
    assert not any("answer" in e for e in entries)
    assert person["speaker"] == {"kind": "person", "id": "person:bot:u-user1", "name": "@user1"}
    assert person["text"] == "调用一直报 502，从中午开始的，帮看下"
    assert person["visible_in_chat"] is True and person["side_talk"] is False
    assert posted["text"] == "收到，在查了。" and posted["visible_in_chat"] is True
    assert [t["arg"] for t in card["tools"]] == [
        "echo 1284 upstream timeouts",
        "echo retry 0ms",
    ]
    assert all(t["status"] == "completed" for t in card["tools"]) and card["live"] is False
    assert card["tools"][0]["result"] == "1284 upstream timeouts"
    assert card["side_talk"] is True  # invisible to the group
    assert spawn["handoff"] == spawn["handoff"] | {
        "direction": "spawn",
        "child_session_id": worker,
        "child_worker": "cc",
        "cwd": "relaydesk/fix-502",
    }
    assert spawn["text"] == BRIEF and spawn["side_talk"] is True
    assert said["text"] == "找到原因了，在修。" and said["visible_in_chat"] is True
    assert back["handoff"]["direction"] == "child_ended" and back["side_talk"] is True
    assert back["handoff"]["report"] == REPORT
    assert back["text"] == (
        "Claude Code（fix-502）已完成。\n\n做了：重试改成退避。\n验过\nmake check 全过。"
    )
    assert asked["ask_id"] == ask["id"] and asked["side_talk"] is True
    # The question does not park the turn: the agent carries on after it.
    assert waiting["text"] == "等主人定。" and waiting["visible_in_chat"] is False
    assert [e["seq"] for e in entries] == list(range(1, 9))
    assert entries[0]["id"] == f"{conv}#1"

    first = await world.sessions.entry_page(conv, limit=3)
    assert len(first["items"]) == 3 and first["next_cursor"] == "3"
    rest = await world.sessions.entry_page(conv, cursor=first["next_cursor"], limit=10)
    assert [e["seq"] for e in rest["items"]] == [4, 5, 6, 7, 8] and rest["next_cursor"] is None

    session = await world.sessions.get(conv)
    assert_matches("getSession", 200, session)
    assert session["status"] == "waiting" and session["open_asks"] == [ask["id"]]
    assert session["title"] == "群「relaydesk 用户群」" and session["is_group"] is True
    assert session["place"]["kind"] == "chat" and session["channel"] == "bot"
    assert session["started_by"]["name"] == "@user1"
    assert session["thing_id"] == ask["thing_id"]


async def test_a_background_notice_is_not_said_by_the_owner(world: World, tmp_path: Path) -> None:
    # Ending any sooner, it would be told of in the same turn.
    done = tmp_path / "done"
    command = f"until [ -e {done} ]; do sleep 0.05; done"
    background = {"command": command, "description": "跑测试", "run_in_background": True}
    world.script("main", reply("", ("Bash", background)), reply("在跑。"), reply("跑完了。"))
    await start_host(world)
    await world.routing.owner_message("跑一下测试", agent_id="main")

    async def told(text: str) -> list[dict[str, Any]]:
        items = (await world.sessions.entry_page("dm-main"))["items"]
        return items if any(e.get("text") == text for e in items) else []

    await until(lambda: told("在跑。"))
    done.touch()
    items = await until(lambda: told("跑完了。"))
    assert [e["text"] for e in items if e["speaker"]["kind"] == "owner"] == ["跑一下测试"]
    [note] = [e for e in items if e["kind"] == "note"]
    assert note["text"] == "后台任务「跑测试」已完成"


async def test_worker_events_normalise(world: World) -> None:
    conv, worker, _ = await the_502_story(world)

    page = await world.sessions.entry_page(worker)
    assert_matches("listSessionEntries", 200, page)
    brief, said, card, report = page["items"]
    assert brief["speaker"]["id"] == "cs" and brief["text"] == BRIEF
    assert said["speaker"] == {"kind": "worker", "id": "cc", "name": "Claude Code", "icon": "cc"}
    assert [t["name"] for t in card["tools"]] == ["Read", "Bash"]
    assert card["duration"] == "不到 1 秒"
    assert card["tools"][1] == {
        "name": "Bash",
        "arg": "make check",
        "status": "completed",
        "result": "42 passed",
        "input": {"command": "make check"},
        "result_lines": 1,
    }
    assert report["report"] == REPORT
    assert report["text"] == "重试改成退避，最多 3 次。make check 全过（42 个）"

    session = await world.sessions.get(worker)
    assert_matches("getSession", 200, session)
    assert session["status"] == "done" and session["start_source"] == "agent"
    assert session["started_by"]["id"] == "cs" and session["parent_session_id"] == conv
    assert session["root_session_id"] == conv
    assert session["branch"] == "fix-502" and session["report"] == REPORT

    # An owner-started worker asking the owner, still running a tool.
    world.workers.add("w-own", branch="wip-10", title="wip-10")
    world.workers.emit(
        "w-own",
        {
            "type": "tool",
            "phase": "start",
            "call_id": "x",
            "name": "Bash",
            "arg": {"command": "uv run pytest -q"},
        },
    )
    own = await world.sessions.get("w-own")
    assert own["now"] == "uv run pytest -q" and own["start_source"] == "owner"
    world.workers.emit(
        "w-own",
        {
            "type": "asked",
            "ask_id": "q1",
            "kind": "question",
            "questions": [{"question": "用哪个端口？", "options": [{"label": "8080"}]}],
        },
    )
    await world.asks.sync()
    items = (await world.sessions.entry_page("w-own"))["items"]
    assert [e["kind"] for e in items] == ["tool", "ask"]
    assert items[0]["live"] is True
    assert (await world.sessions.get("w-own"))["status"] == "waiting"
    listed = {"items": await world.sessions.list_sessions(include_old=True)}
    assert_matches("listSessions", 200, listed)
    assert {s["id"] for s in listed["items"]} >= {conv, worker, "w-own"}


async def test_tool_steps_carry_input_and_cut_long_results(world: World) -> None:
    world.workers.add("w-long", branch="long", title="long")
    log = "\n".join(f"line {n}" for n in range(1, 801))
    patch = "x" * 3000
    events = [
        ("t1", "Bash", {"command": "pytest -q"}, log, True),
        ("t2", "Edit", {"file_path": "a.py", "old_string": "a", "new_string": patch}, "ok", False),
    ]
    for call_id, name, arg, result, failed in events:
        world.workers.emit(
            "w-long",
            {"type": "tool", "phase": "start", "call_id": call_id, "name": name, "arg": arg},
        )
        world.workers.emit(
            "w-long",
            {
                "type": "tool",
                "phase": "end",
                "call_id": call_id,
                "result": result,
                "is_error": failed,
            },
        )
    page = await world.sessions.entry_page("w-long")
    assert_matches("listSessionEntries", 200, page)
    [card] = page["items"]
    bash, edit = card["tools"]
    assert bash["status"] == "error" and bash["input"] == {"command": "pytest -q"}
    assert bash["result_lines"] == 800 and bash["cut"] is True
    assert len(bash["result"]) == 1500 and bash["result"].startswith("line 1\nline 2")
    assert edit["cut"] is True and len(edit["input"]["new_string"]) == 1500
    assert edit["input"]["old_string"] == "a" and edit["result"] == "ok"

    whole = await world.sessions.tool_call("w-long", card["seq"], 0)
    assert_matches("getSessionToolCall", 200, whole)
    assert whole["result"] == log and whole["status"] == "error" and not whole.get("cut")
    assert (await world.sessions.tool_call("w-long", card["seq"], 1))["input"][
        "new_string"
    ] == patch
    with pytest.raises(KeyError):
        await world.sessions.tool_call("w-long", card["seq"], 2)
    with pytest.raises(KeyError):
        await world.sessions.tool_call("w-long", card["seq"] + 1, 0)


async def test_worker_tool_args_drop_the_worktree_root(world: World) -> None:
    world.workers.add("w-path", branch="path", title="path")
    root = "/work/relaydesk/fix-502"
    world.workers.emit(
        "w-path",
        {
            "type": "tool",
            "phase": "start",
            "call_id": "r",
            "name": "Read",
            "arg": {"file_path": f"{root}/src/app.py"},
        },
    )
    items = (await world.sessions.entry_page("w-path"))["items"]
    [card] = [e for e in items if e["kind"] == "tool"]
    assert card["tools"][0]["arg"] == "src/app.py"
    assert card["tools"][0]["input"]["file_path"] == f"{root}/src/app.py"


async def test_a_stopped_worker_thing_uses_its_note_as_result(world: World) -> None:
    world.workers.add("w-stop", branch="stop", title="stop")
    await world.things.record_start("w-stop", {"kind": "owner", "text": "跑一下"})
    world.workers.emit("w-stop", {"type": "ended", "failure": "crashed", "message": "boom"})
    await world.things.refresh("w-stop", "worker")
    [thing] = await world.things.list_things()
    assert thing["result"] == "已停止：boom"


async def test_the_thing_closes_through_the_answer_turn(world: World) -> None:
    conv, worker, ask = await the_502_story(world)
    thing_id = ask["thing_id"]
    thing = await world.things.get(thing_id)
    assert thing["status"] == "waiting"
    assert thing["session_ids"] == [conv, worker]
    assert thing["title"] == "调用一直报 502，从中午开始的，帮看下"

    await world.asks.answer(ask["id"], picked_index=0)
    await world.settle()
    done = await world.things.get(thing_id)
    assert_matches("getThing", 200, done)
    assert done["status"] == "done"
    assert done["result"] == "合了，已部署。"
    assert world.channel.sent[-1].text == "修好了，已经上线，再有问题叫我。"

    trace = await world.things.trace(thing_id)
    assert_matches("getThingTrace", 200, trace)
    lanes = [lane["id"] for lane in trace["lanes"]]
    assert lanes == ["person:person:bot:u-user1", "agent:cs", f"worker:{worker}", "owner"]
    hands = [
        (s["lane"], s["handoff_to_lane"], s["handoff_label"])
        for s in trace["steps"]
        if s["kind"] == "handoff"
    ]
    assert hands == [
        ("agent:cs", f"worker:{worker}", "启动（读写）"),
        (f"worker:{worker}", "agent:cs", "返回结果"),
        ("agent:cs", "owner", "待确认"),
        ("owner", "agent:cs", "合并并部署"),
    ]
    session_trace = await world.sessions.session_trace(conv)
    assert_matches("getSessionTrace", 200, session_trace)
    assert session_trace["thing"]["id"] == thing_id
    chain = [a["name"] for a in await world.things.chain(thing_id)]
    assert chain[0] == "@user1" and "Claude Code" in chain and chain[-1] == "relaydesk 客服"


async def test_tree_shows_live_and_idle(world: World) -> None:
    conv, worker, _ask = await the_502_story(world)
    world.workers.add("w-run", branch="fix-502", title="fix-502")
    world.workers.add(
        "w-child",
        branch="fix-502",
        started_by={"kind": "agent", "id": "cs"},
        conversation_id=conv,
    )

    tree = await world.sessions.tree()
    assert_matches("getTree", 200, tree)
    agents = {a["agent"]["id"]: a for a in tree["agents"]}
    cs = agents["cs"]
    assert [s["id"] for s in cs["sessions"]] == [conv]
    assert cs["sessions"][0]["status"] == "waiting" and cs["open_asks"] == 1
    assert [s["id"] for s in cs["worker_sessions"]] == ["w-child", worker]
    assert cs["busy"] is True
    assert agents["main"]["agent"]["dm_session_id"] == "dm-main"
    [project] = tree["projects"]
    branches = {b["name"]: b for b in project["branches"]}
    assert branches["fix-502"]["listed_as"] == "live"
    assert branches["old-idea"]["listed_as"] == "idle"
    # The owner's main checkout is always a synthetic base workspace node.
    base = branches["main"]
    assert base["main_checkout"] is True and base["sessions"] == []
    # One worktree hosts three sessions: the row carries them all, newest first.
    fix = branches["fix-502"]
    assert {s["id"] for s in fix["sessions"]} == {worker, "w-run", "w-child"}
    assert fix["session"]["id"] == fix["sessions"][0]["id"]
    assert project["idle_count"] == 2
    assert [p["id"] for p in tree["quiet_projects"]] == ["noeta"]
    assert tree["open_ask_count"] == 1

    found = await world.sessions.tree(query="old")
    assert [b["name"] for b in found["projects"][0]["branches"]] == ["old-idea"]
    assert found["agents"][1]["sessions"] == []
    assert [s["id"] for s in await world.sessions.search("用户群")] == [conv]


async def test_tree_orders_owner_first_then_name(world: World) -> None:
    def agent(agent_id: str, name: str, owner: bool) -> AgentInfo:
        return AgentInfo(
            id=agent_id,
            name=name,
            description="",
            color=None,
            icon=None,
            model=None,
            effort=None,
            machine=None,
            mcp_servers=(),
            skills=(),
            is_owner_assistant=owner,
            path=f"agents/{agent_id}",
        )

    ordered = [
        agent("zeta", "Zeta", False),
        agent("alpha", "alpha", False),
        agent("main", "Owner", True),
    ]

    async def list_agents() -> list[AgentInfo]:
        return ordered

    world.agents.list_agents = list_agents  # type: ignore[method-assign]
    tree = await world.sessions.tree()
    assert [(a["agent"]["id"], a["agent"]["order"]) for a in tree["agents"]] == [
        ("main", 0),
        ("alpha", 1),
        ("zeta", 2),
    ]


async def test_tree_keeps_done_branch_worker_waiting_on_merge_ask(world: World) -> None:
    _conv, worker, ask = await the_502_story(world)
    tree = await world.sessions.tree()
    cs = {a["agent"]["id"]: a for a in tree["agents"]}["cs"]
    assert worker in [s["id"] for s in cs["worker_sessions"]]
    row = next(s for s in cs["worker_sessions"] if s["id"] == worker)
    assert row["status"] == "done"

    # A done worker on a branch absent from the live branch list drops off.
    world.workers.set(worker, branch="gone-merged")
    tree = await world.sessions.tree()
    cs = {a["agent"]["id"]: a for a in tree["agents"]}["cs"]
    assert worker not in [s["id"] for s in cs["worker_sessions"]]

    # Back on a live branch, but the open ask is answered: the worker drops.
    world.workers.set(worker, branch="fix-502")
    await world.asks.answer(ask["id"], "先不合")
    tree = await world.sessions.tree()
    cs = {a["agent"]["id"]: a for a in tree["agents"]}["cs"]
    assert worker not in [s["id"] for s in cs["worker_sessions"]]


async def test_tree_plugin_error_only_for_enabled_broken_plugins(world: World) -> None:
    async def listed() -> list[dict[str, Any]]:
        return [
            {"id": "ok", "enabled": True, "error": False},
            {"id": "broken-off", "enabled": False, "error": True},
            {"id": "broken-on", "enabled": True, "error": True},
        ]

    world.sessions.plugins.list_installed = listed  # type: ignore[method-assign]
    tree = await world.sessions.tree()
    assert tree["plugin_error"] is True

    async def healthy() -> list[dict[str, Any]]:
        return [{"id": "broken-off", "enabled": False, "error": True}]

    world.sessions.plugins.list_installed = healthy  # type: ignore[method-assign]
    assert (await world.sessions.tree())["plugin_error"] is False


async def test_tree_rows_use_channel_icon_time_and_hide_agent_chats(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    conv, _worker, _ask = await the_502_story(world)
    monkeypatch.setattr(
        world.sessions.plugins,
        "icon_for_channel",
        lambda name: "tg" if name == "bot" else None,
    )

    # An agent-to-agent conversation owned by main (peer cs), started from cs's chat:
    # an outsider one, hidden like any agent chat.
    await world.routing.agent_message(from_conversation=conv, to_agent="main", text="pass it on")
    agent_chat_id = "outside-main-cs"
    assert any(c["id"] == agent_chat_id for c in await world.routing.conversations())

    tree = await world.sessions.tree()
    assert_matches("getTree", 200, tree)
    agents = {a["agent"]["id"]: a for a in tree["agents"]}
    cs_rows = agents["cs"]["sessions"]
    assert [s["id"] for s in cs_rows] == [conv]
    chat_row = cs_rows[0]
    assert chat_row["icon"] == "tg"
    assert re.fullmatch(r"\d\d:\d\d", chat_row["time_label"] or "")
    assert agent_chat_id not in [s["id"] for a in tree["agents"] for s in a["sessions"]]


async def test_the_overview_follows_the_work(world: World) -> None:
    conv, _worker, ask = await the_502_story(world)
    world.workers.add("w-run", branch="skeleton", title="skeleton")

    overview = await world.sessions.overview()
    assert_matches("getOverview", 200, overview)
    assert [a["id"] for a in overview["open_asks"]] == [ask["id"]]
    [running] = overview["running"]
    assert running["session"]["id"] == "w-run" and running["title"] == "skeleton"

    await world.asks.answer(ask["id"], picked_index=0)
    await world.settle()
    overview = await world.sessions.overview()
    assert_matches("getOverview", 200, overview)
    assert overview["open_asks"] == []
    [done] = await world.things.list_things(status=("done",))
    assert done["title"] == "调用一直报 502，从中午开始的，帮看下"
    assert done["result"] == "合了，已部署。" and done["root_session_id"] == conv
    counts = {c["actor"]["id"]: c["count"] for c in overview["conversations_today"]}
    assert counts["cs"] == 1 and counts["cc"] == 2
    subs = {c["actor"]["id"]: c.get("sub") for c in overview["conversations_today"]}
    assert subs["cs"] == "relaydesk 用户群"
    assert subs["cc"] in ("1 个分支", "2 个分支")


async def test_owner_started_worker_shows_its_brief_once_and_is_a_thing(world: World) -> None:
    world.workers.add("w-own", branch="health", title="加个健康检查")
    thing_id = await world.things.record_start(
        "w-own", {"kind": "owner", "text": "加个 /healthz 健康检查"}
    )
    assert thing_id == "tw-w-own"
    world.workers.emit("w-own", {"type": "said", "text": "改好了，加了 /healthz。"})

    overview = await world.sessions.overview()
    [running] = overview["running"]
    assert running["thing_id"] == thing_id and running["title"] == "加个 /healthz 健康检查"

    world.workers.emit("w-own", {"type": "ended", "final_text": "改好了，加了 /healthz。"})
    await world.things.refresh("w-own", "worker")
    items = (await world.sessions.entry_page("w-own"))["items"]
    assert [(e["speaker"]["kind"], e["text"]) for e in items] == [
        ("owner", "加个 /healthz 健康检查"),
        ("worker", "改好了，加了 /healthz。"),
    ]
    session = await world.sessions.get("w-own")
    assert session["thing_id"] == thing_id and session["start_source"] == "owner"
    assert session["root_session_id"] == "w-own"

    done = await world.things.get(thing_id)
    assert (done["status"], done["result"]) == ("done", "改好了，加了 /healthz。")


async def test_a_worker_shows_what_it_was_told_and_which_replies_are_answers(
    world: World,
) -> None:
    world.workers.add("w-own", branch="health")
    await world.things.record_start("w-own", {"kind": "owner", "text": "加个检查"})
    call = {"type": "tool", "phase": "start", "call_id": "c", "name": "Bash", "arg": {}}
    for event, speaker in (
        ({"type": "said", "text": "先看看。"}, None),
        (call, None),
        ({"type": "said", "text": "加好了。"}, None),
        ({"type": "ended", "final_text": "加好了。"}, None),
        ({"type": "told", "text": "测试呢？"}, {"kind": "agent", "id": "main"}),
        ({"type": "said", "text": "补上了。"}, None),
        ({"type": "ended", "final_text": "补上了。"}, None),
        ({"type": "told", "text": "谢谢"}, {"kind": "owner", "id": "owner"}),
        ({"type": "told", "text": "请继续"}, {"kind": "system"}),
        # Its report, a last tidying up, and a word that came just before the end.
        ({"type": "said", "text": "都好了。"}, None),
        (call, None),
        ({"type": "told", "text": "辛苦"}, {"kind": "worker", "id": "w-own"}),
        ({"type": "ended", "final_text": "都好了。"}, None),
    ):
        world.workers.emit("w-own", event, speaker=speaker)
    page = await world.sessions.entry_page("w-own")
    assert_matches("listSessionEntries", 200, page)
    assert [
        (e["speaker"]["name"], e["text"], e.get("answer"))
        for e in page["items"]
        if e["kind"] != "tool"
    ] == [
        ("你", "加个检查", None),
        ("Claude Code", "先看看。", False),
        ("Claude Code", "加好了。", True),
        ("主 Bot", "测试呢？", None),
        ("Claude Code", "补上了。", True),
        ("你", "谢谢", None),
        ("Prakta", "请继续", None),
        ("Claude Code", "都好了。", True),
        ("Claude Code", "辛苦", None),
    ]


async def test_a_chat_only_turn_is_no_thing_but_counts_as_a_conversation(world: World) -> None:
    world.script(
        "cs",
        reply("我查一下。", ("Bash", {"command": "echo resets at 00:00"})),
        reply("按天，0 点重置。"),
    )
    await start_host(world)
    await world.sessions.start()
    await world.group_message("额度是按天重置的吗？", "m1")
    await world.settle()

    assert [s.text for s in world.channel.sent] == ["我查一下。", "按天，0 点重置。"]
    assert await world.things.list_things() == []
    overview = await world.sessions.overview()
    assert [c["actor"]["id"] for c in overview["conversations_today"]] == ["cs"]


async def test_scheduled_runs_fold_out_of_rows_and_the_count(world: World) -> None:
    world.script("cs", reply("整理好了。"), reply("按天，0 点重置。"))
    await start_host(world)
    await world.sessions.start()
    run = await world.routing.deliver_scheduled(
        schedule_id="tidy", agent_id="cs", text="整理记忆", title="整理记忆"
    )
    await world.settle()
    await world.group_message("额度是按天重置的吗？", "m1")
    await world.settle()

    tree = await world.sessions.tree()
    assert_matches("getTree", 200, tree)
    cs = next(a for a in tree["agents"] if a["agent"]["id"] == "cs")
    assert run["session_id"] not in [s["id"] for s in cs["sessions"]]
    assert [s["id"] for s in cs["scheduled_sessions"]] == [run["session_id"]]
    overview = await world.sessions.overview()
    [talks] = overview["conversations_today"]
    assert (talks["actor"]["id"], talks["count"], talks["with_others"]) == ("cs", 1, 1)


async def test_every_run_of_an_automation_stays_in_its_conversation(world: World) -> None:
    world.script("cs", reply("第一份。"), reply("第二份。"))
    await start_host(world)
    await world.sessions.start()
    run: dict[str, Any] = {}
    for text in ("今天的新闻", "明天的新闻"):
        run = await world.routing.deliver_scheduled(schedule_id="news", agent_id="cs", text=text)
        await world.settle()
    page = await world.sessions.entry_page(run["session_id"])
    said = [e["text"] for e in page["items"] if e.get("text")]
    assert said == ["今天的新闻", "第一份。", "明天的新闻", "第二份。"]


async def test_overview_running_puts_terminal_sessions_last(world: World) -> None:
    world.workers.add("w-agent", branch="skeleton", title="搭新服务的骨架")
    world.workers.add(
        "w-term",
        branch="main",
        title="main",
        started_by={"kind": "terminal"},
    )
    overview = await world.sessions.overview()
    assert [r["session"]["id"] for r in overview["running"]] == ["w-agent", "w-term"]
    assert overview["running"][1]["session"]["own_terminal"] is True


async def test_conversation_now_is_the_live_tool_call(world: World) -> None:
    task_id = "task-running"

    def event(kind: str, data: dict[str, Any]) -> Any:
        return type("E", (), {"type": kind, "data": data})()

    live = [
        event("ToolFinished", {"result": {"call_id": "old"}}),
        event(
            "ToolStarted",
            {"call": {"name": "Bash", "input": {"command": "relaydesk quota --user user2"}}},
        ),
    ]

    async def fake_events(task: str) -> list[Any]:
        assert task == task_id
        return live

    world.sessions.noeta_host.events = fake_events  # type: ignore[method-assign]
    assert await world.sessions._conversation_now({"current_task_id": task_id}) == (
        "relaydesk quota --user user2"
    )
    # The newest event is a finish: the agent is between calls, no action.
    live[-1] = event("ToolFinished", {"result": {"call_id": "c1"}})
    assert await world.sessions._conversation_now({"current_task_id": task_id}) is None
    assert await world.sessions._conversation_now({"current_task_id": ""}) is None


async def test_preview_finds_the_dev_server(world: World) -> None:
    world.workers.add("w-ui", branch="quota-page")
    world.workers.emit(
        "w-ui",
        {
            "type": "tool",
            "phase": "start",
            "call_id": "d",
            "name": "Bash",
            "arg": {"command": "pnpm dev"},
        },
    )
    preview = await world.sessions.preview("w-ui")
    assert_matches("getSessionPreview", 200, preview)
    assert preview["url"] is None
    world.workers.emit(
        "w-ui",
        {
            "type": "tool",
            "phase": "end",
            "call_id": "d",
            "result": "VITE ready\n  ➜  Local:   http://localhost:5173/quota\n",
        },
    )
    preview = await world.sessions.preview("w-ui")
    assert_matches("getSessionPreview", 200, preview)
    assert preview == preview | {"url": "http://localhost:5173/quota", "status": "running"}
    world.workers.emit(
        "w-ui",
        {
            "type": "tool",
            "phase": "end",
            "call_id": "e",
            "result": "see http://localhost.evil.com/ or http://localhost@evil.com/x",
        },
    )
    assert (await world.sessions.preview("w-ui"))["url"] == "http://localhost:5173/quota"
    with pytest.raises(KeyError):
        await world.sessions.preview("nope")


async def test_live_snapshots_and_appends(world: World) -> None:
    world.script(
        "main", reply("在的。"), reply("", ("Bash", {"command": "echo hi"})), reply("好了")
    )
    await start_host(world)
    await world.sessions.start()
    found, tree = await world.live.snapshot("tree")
    assert found
    assert_matches("getTree", 200, tree)
    found, overview = await world.live.snapshot("overview")
    assert found
    assert_matches("getOverview", 200, overview)

    await world.routing.owner_message("在吗", agent_id="main")
    await world.settle()
    found, snap = await world.live.snapshot("session:dm-main")
    assert found and [e["text"] for e in snap["items"]] == ["在吗", "在的。"]
    assert_matches("getSession", 200, snap["session"])

    async with world.live.subscribe(["session:dm-main", "tree", "overview"]) as feed:
        await world.routing.owner_message("跑一下", agent_id="main")
        appended: list[dict[str, Any]] = []
        topics: set[str] = set()

        async def collect() -> bool:
            event: LiveEvent = await feed.get(timeout=10)
            topics.add(event.topic)
            if event.topic == "session:dm-main" and event.op == "append":
                appended.append(event.data)
            return any(e.get("text") == "好了" for e in appended) and {"tree", "overview"} <= topics

        await until(collect, timeout=20)
    assert [e["kind"] for e in appended][:2] == ["message", "tool"]
    assert appended[0]["text"] == "跑一下" and appended[0]["seq"] == 3


def thinking(thought: str, response: Any) -> Any:
    """``response`` with the model's reasoning before its content."""
    message = response.message
    content = [Thinking(text=thought, signature="sig"), *message.content]
    return msgspec.structs.replace(
        response, message=msgspec.structs.replace(message, content=content)
    )


async def test_thoughts_fold_into_entries(world: World) -> None:
    world.script(
        "main",
        thinking("先看日志", reply("", ("Bash", {"command": "echo a"}))),
        thinking("再查一处", reply("", ("Bash", {"command": "echo b"}))),
        thinking("够了", reply("查完了。")),
    )
    await start_host(world)
    await world.sessions.start()
    await world.routing.owner_message("查一下", agent_id="main")
    await world.settle()
    page = await world.sessions.entry_page("dm-main")
    assert_matches("listSessionEntries", 200, page)
    entries = page["items"]
    assert [e["kind"] for e in entries] == ["message", "thought", "tool", "thought", "message"]
    first, card, last = entries[1], entries[2], entries[3]
    assert first["text"] == "先看日志" and first["speaker"]["id"] == "main"
    assert [t["arg"] for t in card["tools"]] == ["echo a", "echo b"]
    assert card["thoughts"] == [{"after": 1, "text": "再查一处"}]
    assert last["text"] == "够了" and entries[4]["text"] == "查完了。"

    world.workers.add("w-think", branch="think", title="think")
    for event in (
        {"type": "thought", "text": "先读", "partial": True},
        {"type": "thought", "text": "先读代码"},
        {"type": "tool", "phase": "start", "call_id": "r", "name": "Read", "arg": {"path": "a"}},
        {"type": "thought", "text": "再跑测试"},
        {"type": "tool", "phase": "end", "call_id": "r", "result": "1 行"},
    ):
        world.workers.emit("w-think", event)
    items = (await world.sessions.entry_page("w-think"))["items"]
    assert [(e["kind"], e.get("text")) for e in items] == [("thought", "先读代码"), ("tool", None)]
    assert items[1]["thoughts"] == [{"after": 1, "text": "再跑测试"}]


async def test_a_conversation_streams_partials(world: World) -> None:
    async def streaming(request: Any, on_delta: Any = None) -> Any:
        assert on_delta is not None
        for piece in ("想一下", "，先看看"):
            on_delta(Delta(kind="thinking", text=piece))
        for piece in ("在", "的", "。"):
            await asyncio.sleep(0.15)
            on_delta(Delta(kind="text", text=piece))
        return reply("在的。")

    world.models["main"].complete = streaming  # type: ignore[method-assign]
    await start_host(world)
    await world.sessions.start()
    partials: list[dict[str, Any]] = []
    appended: list[dict[str, Any]] = []

    def joined(kind: str) -> str:
        return "".join(p["partial"]["text"] for p in partials if p["partial"]["type"] == kind)

    async with world.live.subscribe(["session:dm-main"]) as feed:
        await world.routing.owner_message("在吗", agent_id="main")

        async def collect() -> bool:
            event: LiveEvent = await feed.get(timeout=10)
            if event.op == "upsert" and "partial" in event.data:
                partials.append(event.data)
            elif event.op == "append":
                appended.append(event.data)
            return joined("said") == "在的。" and any(e["text"] == "在的。" for e in appended)

        await until(collect, timeout=20)
    for data in partials:
        validate(data, {"$ref": f"{API_URI}#/components/schemas/LivePartial"})
        assert data["session_id"] == "dm-main" and data["partial"]["partial"] is True
    assert joined("thought") == "想一下，先看看"
    # Fragments that arrive together go out as one frame; the call's first resets.
    assert partials[0]["partial"]["type"] == "thought"
    assert [p.get("reset", False) for p in partials] == [True] + [False] * (len(partials) - 1)
    assert len([p for p in partials if p["partial"]["type"] == "thought"]) == 1


async def test_the_sessions_topic_carries_new_sessions(world: World) -> None:
    world.script("cs", reply("收到。"))
    await start_host(world)
    await world.sessions.start()
    found, snap = await world.live.snapshot("sessions")
    assert found
    assert_matches("listSessions", 200, snap)
    assert "dm-cs" not in {s["id"] for s in snap["items"]}

    async with world.live.subscribe(["sessions"]) as feed:
        await world.routing.owner_message("在吗", agent_id="cs")

        async def upserted() -> dict[str, Any] | None:
            event: LiveEvent = await feed.get(timeout=10)
            assert event.op == "upsert"
            validate(event.data, {"$ref": f"{API_URI}#/components/schemas/LiveSessionUpsert"})
            return event.data["session"] if event.data["session"]["id"] == "dm-cs" else None

        session = await until(upserted, timeout=20)
    assert session["actor"]["id"] == "cs"


async def test_tree_rows_say_who_opened_a_branch_session(world: World) -> None:
    world.workers.add("w-web", branch="fix-502", title="fix-502")
    world.workers.add(
        "w-term",
        branch="old-idea",
        branch_id="relaydesk/old-idea",
        started_by={"kind": "terminal"},
    )
    tree = await world.sessions.tree()
    assert_matches("getTree", 200, tree)
    rows = {
        b["session"]["id"]: b["session"]
        for p in tree["projects"]
        for b in p["branches"]
        if b.get("session")
    }
    assert "w-web" in rows, tree
    assert rows["w-web"]["own_terminal"] is False
    assert rows["w-term"]["own_terminal"] is True


async def test_unread_follows_activity_and_owner_marks(world: World) -> None:
    world.workers.add("w-run", branch="fix-502", title="fix-502")
    world.workers.add(
        "w-term", branch="old-idea", branch_id="relaydesk/old-idea", started_by={"kind": "terminal"}
    )

    async def unread() -> dict[str, bool]:
        tree = await world.sessions.tree()
        assert_matches("getTree", 200, tree)
        rows = [s for p in tree["projects"] for b in p["branches"] for s in b["sessions"]]
        return {s["id"]: s["unread"] for s in rows}

    # Activity before the cutoff (the migration's time) reads as read.
    async with world.db.transaction() as conn:
        await conn.execute("UPDATE prakta.session_reads SET read_at = now() WHERE session_id = '*'")
    assert await unread() == {"w-run": False, "w-term": False}
    world.workers.emit("w-run", {"type": "ended", "final_text": "done"})
    world.workers.emit("w-term", {"type": "said", "text": "the owner typing"})
    assert await unread() == {"w-run": True, "w-term": False}

    session = await world.sessions.mark_read("w-run", read=True)
    assert_matches("markSessionRead", 200, session)
    assert session["unread"] is False
    assert await unread() == {"w-run": False, "w-term": False}

    # Marked unread stays unread until read again, whatever moves.
    assert (await world.sessions.mark_read("w-run", read=False))["unread"] is True
    assert (await world.sessions.get("w-run"))["unread"] is True
    await world.sessions.mark_read("w-run", read=True)
    assert (await world.sessions.get("w-run"))["unread"] is False
    world.workers.emit("w-run", {"type": "said", "text": "one more thing"})
    assert (await world.sessions.get("w-run"))["unread"] is True

    with pytest.raises(KeyError):
        await world.sessions.mark_read("nope", read=True)


async def test_an_agent_dm_has_its_own_tree_row_once_it_is_used(world: World) -> None:
    world.script("cs", reply("收到。"))
    await start_host(world)

    async def cs_row() -> dict[str, Any]:
        tree = await world.sessions.tree()
        return {a["agent"]["id"]: a for a in tree["agents"]}["cs"]

    before = await cs_row()
    assert (before["dm"], before["dm_unread"]) == (None, False)
    await world.routing.owner_message("在吗", agent_id="cs")
    await world.settle()

    row = await cs_row()
    assert (row["dm"]["id"], row["dm"]["unread"], row["dm_unread"]) == ("dm-cs", True, True)
    assert "dm-cs" not in [s["id"] for s in row["sessions"]]
    await world.sessions.mark_read("dm-cs", read=True)
    assert (await cs_row())["dm_unread"] is False


def test_unread_conversations_are_never_folded_away() -> None:
    def row(session_id: str, status: str = "idle", *, unread: bool = False) -> dict[str, Any]:
        return {"id": session_id, "status": status, "unread": unread, "today": True}

    listed = [
        row("run-1", "running"),
        row("run-2", "running"),
        row("wait", "waiting"),
        row("today-1"),
        row("old-unread", unread=True) | {"today": False},
        row("today-2"),
    ]
    rows, overflow = _agent_rows(listed)
    shown = [r["id"] for r in rows[: len(rows) - overflow]]
    assert shown == ["wait", "run-1", "run-2", "old-unread", "today-1"]
    assert overflow == 1
