# ruff: noqa: RUF001
"""An agent's question never blocks: ``ask_owner`` (and ``AskUserQuestion``)
records an ask and returns; the owner's answer comes back as a message."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import pytest
from noeta.testing import reply

from prakta.asks import Asks, noeta_ask_id
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches

ASK_OWNER = {
    "question": "明天下午的评审会你能来吗？",
    "header": "日程",
    "options": [
        {"label": "发出去", "description": "按草稿回复客户甲"},
        {"label": "不回", "description": "先不回复"},
    ],
    "facts": [
        {"label": "日程", "text": "明天 14:00–15:00 你是空的，会在 14:30"},
    ],
    "draft": "能来。业务指标那块我准备 10 分钟，会前把材料发群里。",
    "quote": {"from": "客户甲", "text": "明天下午的评审会你能来吗？要讲一下业务指标那块。"},
    "diff_session": "w502",
}

QUESTION = {
    "questions": [
        {
            "question": "合并 PR #41 并部署？",
            "header": "部署",
            "options": [
                {"label": "合并并部署", "description": "合并后部署，relay 会断 20 秒"},
                {"label": "先不合", "description": "分支留着"},
            ],
            "multiSelect": False,
        }
    ]
}

EDITED_DRAFT = "能来，不过我 14:20 才到，业务指标材料提前发群里。"


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with running_world(database_url, tmp_path) as world:
        await world.asks.start()
        yield world


async def _ask_owner(world: World) -> dict[str, Any]:
    world.script(
        "main",
        reply("", ("ask_owner", ASK_OWNER)),
        reply("问了主人，等回话。"),
        reply("好，我按你定的回复。"),
    )
    await start_host(world)
    await world.routing.owner_message("客户甲问评审会", agent_id="main")
    await world.settle()
    [ask] = await world.asks.list_open()
    return ask


def _tool_results(events: list[Any]) -> list[str]:
    return [str(e.data["result"]) for e in events if e.type == "ToolFinished"]


async def test_ask_owner_records_the_card_and_returns_at_once(world: World) -> None:
    ask = await _ask_owner(world)

    assert_matches("getAsk", 200, ask)
    assert ask["source"] == "conversation" and ask["session_id"] == "dm-main"
    assert ask["title"] == "日程"
    assert ask["question"] == ASK_OWNER["question"]
    assert [o["label"] for o in ask["options"]] == ["发出去", "不回"]
    assert ask["facts"] == ASK_OWNER["facts"]
    assert ask["draft"] == ASK_OWNER["draft"]
    assert ask["quote"] == ASK_OWNER["quote"]
    assert ask["extra_actions"] == [
        {"label": "查看变更", "open_pane": {"tab": "diff", "session_id": "w502"}}
    ]
    # Nothing parked: the turn went on and the task waits for input only.
    assert await world.host.pending_tree("dm-main") == []
    row = await world.host.task_row("dm-main")
    assert row.waiting_on == "input"
    events = await world.host.events("dm-main")
    [result] = _tool_results(events)
    assert "answer will arrive" in result
    [call] = [e.data["call"] for e in events if e.type == "ToolStarted"]
    assert ask["id"] == noeta_ask_id("dm-main", call["id"])
    # A sync of noeta's pending tree leaves the ask alone.
    assert [a["id"] for a in await world.asks.sync()] == [ask["id"]]


async def test_the_answer_arrives_as_a_message_with_the_edited_draft(world: World) -> None:
    ask = await _ask_owner(world)
    await world.asks.update_draft(ask["id"], EDITED_DRAFT)

    answered = await world.asks.answer(ask["id"], picked_index=0)
    assert answered["state"] == "answered" and answered["answer"]["text"] == "发出去"
    await world.settle()

    *_, delivery = await world.routing.deliveries("dm-main")
    assert delivery["cause_kind"] == "ask_answer" and delivery["ref"] == ask["id"]
    assert delivery["speaker"]["kind"] == "owner"
    last = str(world.models["main"].requests[-1])
    assert "主人回答了「明天下午的评审会你能来吗？」：发出去" in last
    assert EDITED_DRAFT in last

    page = await world.sessions.entry_page("dm-main")
    assert_matches("listSessionEntries", 200, page)
    kinds = [(e["kind"], e["speaker"]["kind"], e.get("text")) for e in page["items"]]
    assert kinds == [
        ("message", "owner", "客户甲问评审会"),
        ("ask", "agent", ASK_OWNER["question"]),
        ("message", "agent", "问了主人，等回话。"),
        ("message", "owner", "发出去"),
        ("message", "agent", "好，我按你定的回复。"),
    ]
    # The answer names its ask, so the shell can show what it answers.
    assert page["items"][3]["ask_id"] == ask["id"]
    assert "ask_id" not in page["items"][0]


async def test_settings_of_a_plugin_are_filled_in_on_the_card(world: World) -> None:
    def check(plugin: str, keys: Any) -> list[str]:
        if plugin != "mailbox":
            raise ValueError(f"no plugin {plugin!r}")
        return list(keys)

    world.asks.check_fields = check
    await world.asks.set_notify_target("bot", "owner-dm")
    wanted = {"plugin_id": "mailbox", "keys": ["TOKEN"]}
    asked = {"question": "填写邮箱令牌", "fields": wanted}
    either = [{"label": label, "description": ""} for label in ("填写", "不填")]
    world.script(
        "main",
        reply("", ("ask_owner", {**asked, "fields": {**wanted, "plugin_id": "mail"}})),
        # Options beside the fields would be two ways to say the same.
        reply("", ("ask_owner", {**asked, "options": either})),
        reply("等你填好。"),
        reply("连上了。"),
    )
    await start_host(world)
    await world.routing.owner_message("接上邮箱", agent_id="main")
    await world.settle()
    refused, _ = _tool_results(await world.host.events("dm-main"))
    assert "no plugin 'mail'" in refused
    [ask] = await world.asks.list_open()
    assert_matches("getAsk", 200, ask)
    assert ask["fields"] == wanted and ask["options"] == []
    # There is no number to answer it with from a chat.
    assert "在 Prakta 中" in world.channel.sent[-1].text
    assert "序号" not in world.channel.sent[-1].text

    await world.asks.answer(ask["id"], "已填写")
    await world.settle()
    assert "主人回答了「填写邮箱令牌」：已填写" in str(world.models["main"].requests[-1])


async def test_a_second_answer_is_refused(world: World) -> None:
    ask = await _ask_owner(world)
    await world.asks.answer(ask["id"], "能来")
    again = await world.asks.answer(ask["id"], picked_index=1)
    assert again["answer"]["text"] == "能来"
    await world.settle()
    answers = [
        d for d in await world.routing.deliveries("dm-main") if d["cause_kind"] == "ask_answer"
    ]
    assert len(answers) == 1


async def test_a_group_keeps_replying_while_its_question_is_open(world: World) -> None:
    world.script(
        "cs",
        reply("", ("AskUserQuestion", QUESTION)),
        reply("要部署，等主人确认一下。"),
        reply("在的，还在等主人确认。"),
        reply("", ("post_to_chat", {"text": "合了，已经部署。"})),
        reply("合了，已部署。"),
    )
    await start_host(world)
    await world.sessions.start()
    await world.group_message("502 修好了吗？", "m1")
    await world.settle()
    [conv] = [c for c in await world.routing.conversations() if c["place_kind"] == "chat"]
    [ask] = await world.asks.list_open()
    assert world.channel.sent[-1].text == "要部署，等主人确认一下。"
    assert ask["session_id"] == conv["id"] and ask["question"] == "合并 PR #41 并部署？"
    assert [o["label"] for o in ask["options"]] == ["合并并部署", "先不合"]
    thing_id = ask["thing_id"]
    assert (await world.things.get(thing_id))["status"] == "waiting"
    assert (await world.sessions.get(conv["id"]))["status"] == "waiting"

    # A new group message gets a reply although the question is still open.
    await world.group_message("在吗？", "m2")
    await world.settle()
    assert world.channel.sent[-1].text == "在的，还在等主人确认。"
    assert (await world.asks.get(ask["id"]))["state"] == "open"

    await world.asks.answer(ask["id"], picked_index=0)
    await world.settle()
    assert world.channel.sent[-1].text == "合了，已经部署。"
    assert await world.asks.list_open() == []
    *_, delivery = await world.routing.deliveries(conv["id"])
    assert delivery["cause_kind"] == "ask_answer"
    assert (await world.things.get(thing_id))["status"] == "done"

    entries = (await world.sessions.entry_page(conv["id"]))["items"]
    asked = next(e for e in entries if e["kind"] == "ask")
    assert asked["ask_id"] == ask["id"]
    answer = entries[entries.index(asked) + 1 :]
    assert any(e["speaker"]["kind"] == "owner" and e["text"] == "合并并部署" for e in answer)
    trace = await world.things.trace(thing_id)
    hands = [(s["lane"], s["handoff_label"]) for s in trace["steps"] if s["kind"] == "handoff"]
    assert hands == [("agent:cs", "待确认"), ("owner", "合并并部署")]


async def test_an_open_ask_survives_a_restart(world: World) -> None:
    ask = await _ask_owner(world)
    await world.host.stop()
    restarted = Asks(
        world.db, world.host, cast(Any, world.workers), world.routing, None, world.things
    )
    await start_host(world)

    assert [a["id"] for a in await restarted.sync()] == [ask["id"]]
    await restarted.answer(ask["id"], "不回了")
    await world.settle()
    *_, delivery = await world.routing.deliveries("dm-main")
    assert delivery["cause_kind"] == "ask_answer"
    assert "：不回了" in str(world.models["main"].requests[-1])


async def test_an_urgent_question_reaches_the_owner_at_night(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-chat")
    world.asks.clock = lambda: datetime(2026, 1, 5, 23, 30)
    options = ASK_OWNER["options"]
    world.script(
        "main",
        reply("", ("ask_owner", {"question": "周报先发谁看？", "options": options})),
        reply(
            "",
            ("ask_owner", {"question": "线上挂了，回滚吗？", "options": options, "urgent": True}),
        ),
        reply("问了。"),
    )
    await start_host(world)
    await world.routing.owner_message("盯着线上", agent_id="main")
    await world.settle()

    urgent = {a["question"]: a["urgent"] for a in await world.asks.list_open()}
    assert urgent == {"周报先发谁看？": False, "线上挂了，回滚吗？": True}
    [sent] = world.channel.sent
    assert "线上挂了" in sent.text
