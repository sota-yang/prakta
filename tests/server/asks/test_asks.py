# ruff: noqa: RUF001
"""The asks block through its facade: three sources, answers, notification."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest
from noeta.core.errors import Fatal
from noeta.testing import reply

import prakta_sdk as sdk
from prakta.asks import Asks
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches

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


def asked(ask_id: str, question: str, *labels: str) -> dict[str, Any]:
    return {
        "type": "asked",
        "ask_id": ask_id,
        "kind": "question",
        "questions": [{"question": question, "options": [{"label": x} for x in labels]}],
    }


async def test_three_sources_merge_and_every_answer_routes(world: World) -> None:
    world.script("main", reply("", ("AskUserQuestion", QUESTION)), reply("好，合了。"))
    await start_host(world)
    await world.routing.owner_message("502 修好了就合吧", agent_id="main")
    await world.settle()

    world.workers.add("w-own", title="wip-10")
    world.workers.emit("w-own", asked("q1", "用哪个端口？", "8080", "9090"))
    world.workers.add(
        "w-conv",
        started_by={"kind": "agent", "id": "cs"},
        conversation_id="chat-cs",
    )
    world.workers.emit("w-conv", asked("q2", "改哪个文件？", "a.py", "b.py"))
    world.workers.add("w-fail", worker="codex", model="")
    world.workers.emit(
        "w-fail",
        {
            "type": "ended",
            "failure": "quota",
            "message": "429 usage limit reached",
            "quota": {"resets_at": "2026-12-17T18:00:00+08:00"},
        },
    )

    async with world.live.subscribe(["asks"]) as feed:
        items = await world.asks.sync()
        assert_matches("listAsks", 200, {"items": items})
        by_source = {a["source"]: a for a in items}
        assert sorted(by_source) == ["conversation", "system", "worker"]
        assert len(items) == 3  # the conversation-started worker asks its agent, not the owner

        noeta_ask = by_source["conversation"]
        assert noeta_ask["session_id"] == "dm-main"
        assert noeta_ask["question"] == "合并 PR #41 并部署？"
        assert [o["label"] for o in noeta_ask["options"]] == ["合并并部署", "先不合"]
        assert noeta_ask["allow_text"] is True
        failure = by_source["system"]
        assert failure["title"] == "codex 的额度已用尽"
        assert [f["label"] for f in failure["facts"]] == ["问题", "处理方式", "影响"]
        assert "2026-12-17T18:00:00+08:00" in failure["question"]
        assert failure["allow_text"] is False

        answered = await world.asks.answer(noeta_ask["id"], picked_index=0)
        assert_matches("getAsk", 200, answered)
        assert answered["state"] == "answered"
        assert answered["answer"]["kind"] == "option" and answered["answer"]["text"] == "合并并部署"
        await world.settle()
        *_, delivery = await world.routing.deliveries("dm-main")
        assert delivery["cause_kind"] == "ask_answer" and delivery["ref"] == noeta_ask["id"]
        assert "合并并部署" in delivery["text"]

        await world.asks.answer(by_source["worker"]["id"], "用 8080")
        assert world.workers.answers == [("run-w-own", "q1", "用 8080")]
        with pytest.raises(ValueError):
            await world.asks.answer(failure["id"], "随便")
        await world.asks.answer(failure["id"], picked_index=1)

        removed = set()
        while len(removed) < 3:
            event = await feed.get(timeout=5)
            if event.op == "remove":
                removed.add(event.data["id"])
        assert removed == {a["id"] for a in items}

    assert await world.asks.list_open() == []
    again = await world.asks.answer(by_source["worker"]["id"], "用 9090")
    assert again["answer"]["text"] == "用 8080"
    assert world.workers.answers == [("run-w-own", "q1", "用 8080")]


def permission(ask_id: str, command: str) -> dict[str, Any]:
    return {
        "type": "asked",
        "ask_id": ask_id,
        "kind": "permission",
        "title": "Allow Bash",
        "tool_name": "Bash",
        "arg": {"command": command},
    }


async def test_a_bot_answers_the_worker_it_started(world: World) -> None:
    world.workers.add("w-bot", conversation_id="dm-main")
    world.workers.emit("w-bot", permission("p1", "make test"))
    await world.asks.sync()
    assert await world.asks.list_open() == []  # not the owner's to answer
    [ask] = await world.asks.of_worker("w-bot")
    assert (ask["kind"], ask["title"]) == ("permission", "Allow Bash")

    # Words that say neither yes nor no must not let it run.
    with pytest.raises(ValueError, match="allow or deny"):
        await world.asks.answer_worker("w-bot", "先等等")
    with pytest.raises(ValueError):
        await world.asks.answer_worker("w-bot", picked_index=2)
    assert world.workers.answers == []
    answered = await world.asks.answer_worker("w-bot", "Allow")
    assert answered == ask
    assert world.workers.answers == [("run-w-bot", "p1", "allow")]
    with pytest.raises(LookupError):
        await world.asks.answer_worker("w-bot", "allow")

    world.workers.emit("w-bot", asked("q1", "哪个端口？", "8080", "9090"))
    world.workers.emit("w-bot", permission("p2", "make lint"))
    with pytest.raises(ValueError, match="2 answers"):
        await world.asks.answer_worker("w-bot", "9090")
    first, second = await world.asks.of_worker("w-bot")
    await world.asks.answer_worker("w-bot", picked_index=1, ask_id=first["id"])
    await world.asks.answer_worker("w-bot", picked_index=1, ask_id="p2")
    assert second["kind"] == "permission"
    assert world.workers.answers[1:] == [("run-w-bot", "q1", "9090"), ("run-w-bot", "p2", "deny")]


async def test_the_owners_card_closes_when_their_worker_is_answered(world: World) -> None:
    world.workers.add("w-own")
    world.workers.emit("w-own", permission("p1", "make test"))
    await world.asks.answer_worker("w-own", "deny")
    assert world.workers.answers == [("run-w-own", "p1", "deny")]
    assert await world.asks.sync() == []


async def test_a_channel_chosen_without_a_chat_notifies_the_owners_dm_there(world: World) -> None:
    # Chosen before the owner ever wrote to the bot there: nowhere to send yet.
    await world.asks.set_notify_target("bot")
    world.workers.add("w-own")
    world.workers.emit("w-own", asked("q1", "用哪个端口？", "8080", "9090"))
    [early] = await world.asks.sync()
    assert world.channel.sent == [] and early["notified_channels"] == []
    assert await world.routing.owner_dm_chat("bot") is None

    world.script("main", reply("在。"))
    world.script("cs", reply("收到。"))
    await start_host(world)
    owner = {"channel": "bot", "sender_id": "u-owner", "sender_name": "主人", "is_owner": True}
    await world.routing.inbound(
        sdk.InboundMessage(chat_id="owner-chat", text="在吗", message_id="m1", **owner)
    )
    # The owner speaking in a group is not their DM with the bot.
    await world.routing.inbound(
        sdk.InboundMessage(chat_id="g1", chat_kind="group", text="大家好", message_id="m2", **owner)
    )
    await world.settle()
    assert await world.routing.owner_dm_chat("bot") == "owner-chat"

    world.workers.emit("w-own", asked("q2", "改哪个文件？", "a.py", "b.py"))
    await world.asks.sync()
    [sent] = [m for m in world.channel.sent if "改哪个文件？" in m.text]
    assert sent.chat_id == "owner-chat" and "1. a.py" in sent.text


async def test_open_asks_are_newest_first(world: World) -> None:
    first = await world.asks.create_worker_ask(
        run_id="run-a",
        ask_id="q-a",
        kind="question",
        title="older",
        question="older question?",
        options=[{"label": "a"}],
        session_id="w-a",
    )
    second = await world.asks.create_worker_ask(
        run_id="run-b",
        ask_id="q-b",
        kind="question",
        title="newer",
        question="newer question?",
        options=[{"label": "b"}],
        session_id="w-b",
    )
    # Same-clock insertion order is id order; force the first one earlier.
    async with world.db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.asks SET created_at = created_at - interval '1 hour' WHERE id = %s",
            (first["id"],),
        )
    [newest, older] = await world.asks.list_open()
    assert newest["id"] == second["id"]
    assert older["id"] == first["id"]


async def test_a_request_answered_elsewhere_expires(world: World, tmp_path: Path) -> None:
    target = tmp_path / "never.txt"
    world.script("main", reply("", ("Bash", {"command": f"touch {target}"})), reply("好。"))
    await start_host(world)
    task = await world.host.create_task("main", "合吧", config={"permission_mode": "default"})
    await world.host.wait(task, timeout=30)
    [ask] = await world.asks.sync_noeta_tree(task)

    [pending] = await world.host.pending_tree(task)
    await world.host.answer(task, pending.request_id, "deny")
    await world.host.wait(task, timeout=30)
    assert await world.asks.sync() == []
    assert (await world.asks.get(ask["id"]))["state"] == "answered"
    assert not target.exists()


async def test_approval_answers_allow(world: World, tmp_path: Path) -> None:
    target = tmp_path / "merged.txt"
    world.script("main", reply("", ("Bash", {"command": f"touch {target}"})), reply("合了"))
    await start_host(world)
    task = await world.host.create_task("main", "合吧", config={"permission_mode": "default"})
    await world.host.wait(task, timeout=30)
    [ask] = await world.asks.sync_noeta_tree(task)
    assert ask["options"][0]["label"] == "允许"
    assert ask["facts"][0]["label"] == "问题"
    # An approval card still blocks: the task waits on it.
    assert (await world.host.task_row(task)).waiting_on == "approval"
    assert not target.exists()

    await world.asks.answer(ask["id"], picked_index=0)
    await until(lambda: asyncio.sleep(0, target.exists()))
    assert await world.host.pending_tree(task) == []


async def test_an_action_ask_applies_its_stored_spec_once_after_a_restart(world: World) -> None:
    world.script("main", reply("好。"), reply("知道了。"), reply("好吧。"))
    await start_host(world)
    await world.routing.owner_message("在吗", agent_id="main")
    await world.settle()
    spec = {"worker": "cc", "project_id": "relaydesk", "prompt": "fix it"}
    first = await world.asks.create_action_ask(
        action="worker_start",
        spec=spec,
        session_id="dm-main",
        title="启动 Worker",
        question="**main 要起 cc。**",
        refusal="主人没批准起 Worker。",
    )
    second = await world.asks.create_action_ask(
        action="worker_start",
        spec={**spec, "prompt": "rewrite it"},
        session_id="dm-main",
        title="启动 Worker",
        question="**main 要起 cc。**",
        refusal="主人没批准起 Worker。",
    )
    [shown] = [a for a in await world.asks.list_open(session_id="dm-main") if a["id"] == first]
    assert [o["label"] for o in shown["options"]] == ["批准", "拒绝"]
    assert shown["source"] == "system" and shown["allow_text"] is True

    # A server restart: a new asks block over the same table.
    applied: list[dict[str, Any]] = []

    async def start(stored: dict[str, Any]) -> str:
        applied.append(stored)
        return "主人批准了起 Worker：开工了。"

    workers = cast(Any, world.workers)
    restarted = Asks(world.db, world.host, workers, world.routing, None, world.things)
    restarted.register_action_applier("worker_start", start)
    await restarted.answer(first, picked_index=0)
    await restarted.answer(first, picked_index=1)
    assert applied == [spec]
    await restarted.answer(second, "不行，先别动")
    assert applied == [spec]
    await world.settle()
    told = [
        d["text"]
        for d in await world.routing.deliveries("dm-main")
        if d["cause_kind"] == "ask_answer"
    ]
    assert told == [
        "主人批准了起 Worker：开工了。",
        "主人没批准起 Worker。\n\n主人说：不行，先别动",
    ]
    assert await world.asks.list_open() == []


async def test_model_failure_of_a_turn_becomes_an_ask(world: World) -> None:
    world.script("main", Fatal("401 Unauthorized: invalid api key", status=401))
    await start_host(world)
    await world.routing.owner_message("在吗", agent_id="main")

    async def failure() -> list[dict[str, Any]]:
        return [a for a in await world.asks.list_open() if a["source"] == "system"]

    [ask] = await until(failure)
    assert ask["session_id"] == "dm-main"
    assert ask["title"] == "scripted-main 的登录已过期"
    assert "401" in ask["facts"][0]["text"]


async def test_a_failed_login_of_a_worker_goes_to_whoever_started_it(world: World) -> None:
    failed = {"state": "failed", "failure": "auth_expired", "message": "Please run /login"}
    # The Bot hears of its own in the Worker's report.
    await world.asks.sync_worker(world.workers.add("w-bot", conversation_id="dm-main", **failed))
    assert await world.asks.list_open() == []
    await world.asks.sync_worker(world.workers.add("w-own", **failed))
    [ask] = await world.asks.list_open()
    assert (ask["session_id"], ask["title"]) == ("w-own", "Claude Code 的登录已过期")


async def test_model_failure_retry_parentless_worker_sends_and_parented_wakes_parent(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.workers.add("w-own")
    own_ask = await world.asks.create_model_failure_ask(
        session_id="w-own",
        model="cc",
        failure="auth_expired",
        message="401",
        session_kind="worker",
        run_id="run-w-own",
    )
    parented = world.workers.add("w-parent", conversation_id="dm-main")
    parent_ask = await world.asks.create_model_failure_ask(
        session_id="w-parent",
        model="cc",
        failure="quota",
        message="429",
        session_kind="worker",
        run_id="run-w-parent",
    )
    deliveries: list[tuple[str, str, str]] = []

    async def deliver_answer(conversation: str, text: str, *, ask_id: str) -> None:
        deliveries.append((conversation, text, ask_id))

    monkeypatch.setattr(world.routing, "deliver_answer", deliver_answer)
    await world.asks.answer(own_ask, picked_index=0)
    assert world.workers.sent == [
        ("run-w-own", "模型的登录或额度问题已处理，请继续刚才中断的工作。")
    ]
    assert deliveries == []

    await world.asks.answer(parent_ask, picked_index=0)
    assert world.workers.sent == [
        ("run-w-own", "模型的登录或额度问题已处理，请继续刚才中断的工作。")
    ]
    assert len(deliveries) == 1
    conversation, text, ask_id = deliveries[0]
    assert (conversation, ask_id) == ("dm-main", parent_ask)
    assert "请继续刚才中断的工作" in text
    assert parented["conversation_id"] == "dm-main"


async def test_model_failure_retry_send_failure_reopens_the_ask(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.workers.add("w-own")
    ask_id = await world.asks.create_model_failure_ask(
        session_id="w-own",
        model="cc",
        failure="auth_expired",
        message="401",
        session_kind="worker",
        run_id="run-w-own",
    )

    async def broken_send(run_id: str, text: str, **_: Any) -> None:
        raise RuntimeError("engine offline")

    monkeypatch.setattr(world.workers, "send", broken_send)
    with pytest.raises(ValueError, match="could not continue worker w-own: engine offline"):
        await world.asks.answer(ask_id, picked_index=0)
    assert (await world.asks.raw(ask_id))["status"] == "open"


async def test_new_asks_are_notified_once(world: World) -> None:
    await world.asks.set_notify_target("bot", "owner-dm")
    assert await world.asks.notify_target() == {"channel": "bot", "chat_id": "owner-dm"}
    world.workers.add("w-own")
    world.workers.emit("w-own", asked("q1", "用哪个端口？", "8080", "9090"))

    [ask] = await world.asks.sync()
    await world.asks.sync()
    assert len(world.channel.sent) == 1
    sent = world.channel.sent[0]
    assert sent.chat_id == "owner-dm" and "用哪个端口？" in sent.text and "1. 8080" in sent.text
    assert ask["notified_channels"] == ["bot"]
    assert (await world.asks.get(ask["id"]))["notified_channels"] == ["bot"]
    assert await world.asks.mark_notified(ask["id"], "bot") is False
    assert await world.asks.pending_notifications("bot") == []


async def test_an_applied_action_stays_answered_when_its_message_fails(world: World) -> None:
    await start_host(world)
    applied: list[dict[str, Any]] = []

    async def start(stored: dict[str, Any]) -> str:
        applied.append(stored)
        return "主人批准了起 Worker：开工了。"

    world.asks.register_action_applier("worker_start", start)
    ask_id = await world.asks.create_action_ask(
        action="worker_start",
        spec={"worker": "cc"},
        session_id="dm-main",
        title="启动 Worker",
        question="**main 要起 cc。**",
    )

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("routing is down")

    cast(Any, world.routing).deliver_answer = broken
    answered = await world.asks.answer(ask_id, picked_index=0)
    assert answered["state"] == "answered" and applied == [{"worker": "cc"}]
    again = await world.asks.answer(ask_id, picked_index=0)
    assert again["state"] == "answered" and len(applied) == 1
