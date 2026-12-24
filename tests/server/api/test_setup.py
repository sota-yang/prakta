# ruff: noqa: RUF001
"""The main Bot sets up a Bot, a plugin or a skill: what a turn changed is
found by comparing, shown, and can be taken back."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from noeta.testing import reply

from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio

Act = Callable[[], Awaitable[Any]]


async def turn(world: dict[str, Any], subject: str, act: Act, text: str = "") -> dict[str, Any]:
    """Send ``text``, have the Bot do ``act`` in its turn, and return the
    setup once the turn is over."""
    http, container, model = world["http"], world["container"], world["model"]
    model.steps.clear()

    async def complete(request: Any, on_delta: Any = None) -> Any:
        if not request.tools:
            return reply("名字")  # a side call, not the Bot's turn
        model.requests.append(request)
        await act()
        return reply("好了。")

    model.complete = complete
    sent = await http.post(f"/api/setup/{subject}/messages", json={"text": text} if text else {})
    assert sent.status_code == 200, sent.text
    assert_matches("sendSetupMessage", 200, sent.json())
    async with asyncio.timeout(20):
        while True:
            async with container.db.transaction() as conn:
                cursor = await conn.execute("SELECT bool_or(running) FROM prakta.setup_threads")
                row = await cursor.fetchone()
            if row is not None and not row[0]:
                break
            await asyncio.sleep(0.02)
    got = await http.get(f"/api/setup/{subject}")
    assert_matches("getSetup", 200, got.json())
    return got.json()


async def nothing() -> None:
    return None


def told(world: dict[str, Any]) -> str:
    """What the Bot got to read since it last spoke."""
    new = []
    for message in reversed(world["model"].requests[-1].messages):
        if message.role == "assistant":
            break
        new.append(message.text)
    return "\n".join(reversed(new))


async def test_a_bot_is_changed_and_the_change_taken_back(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    await http.post("/api/agents", json={"name": "评审", "id": "review", "persona": "旧的指令。"})
    before = await http.get("/api/setup/bot/review")
    assert_matches("getSetup", 200, before.json())
    assert before.json() == {"session_id": None, "changes": []}

    async def act() -> None:
        # As its own commands do it, and as a file written on the way.
        await http.patch("/api/agents/review", json={"persona": "新的指令。", "effort": "high"})
        await http.patch("/api/agents/review/plugins/demo_card", json={"actions": {"greet": "off"}})
        soul = container.agents.agent_dir("review") / "skills" / "tea" / "SKILL.md"
        soul.parent.mkdir(parents=True, exist_ok=True)
        soul.write_text("泡茶。\n")
        rule = {"agent_id": "review", "cron": "0 9 * * *", "message": "看一遍", "title": "早上"}
        assert (await http.post("/api/schedules", json=rule)).status_code == 201

    got = await turn(world, "bot/review", act, "话说短一点")
    assert "话说短一点" in told(world) and "旧的指令。" in told(world)
    [change] = got["changes"]
    fields = {f["title"]: (f["before"], f["after"].strip()) for f in change["fields"]}
    when = fields.pop("自动化「早上」")
    assert when[0] == "" and "看一遍" in when[1]
    assert fields == {
        "指令": ("旧的指令。", "新的指令。"),
        "推理强度": ("默认", "高"),
        "Demo Card Plugin：Greet": ("需确认", "禁用"),
        "技能「tea」": ("", "泡茶。"),
    }
    session = await http.get(f"/api/sessions/{got['session_id']}")
    assert session.json()["title"] == "评审"

    # Beside its page, and nowhere else.
    listed = (await http.get("/api/sessions")).json()["items"]
    assert got["session_id"] not in [s["id"] for s in listed]
    assert got["session_id"] not in (await http.get("/api/tree")).text
    assert (await http.get("/api/tasks")).json()["items"] == []

    undone = await http.post(f"/api/setup/changes/{change['id']}/undo")
    assert undone.status_code == 200, undone.text
    assert_matches("undoSetupChange", 200, undone.json())
    assert undone.json()["undone"] is True
    bot = (await http.get("/api/agents/review")).json()
    assert bot["soul"]["body_md"].strip() == "旧的指令。" and bot["effort"] == "medium"
    grants = container.plugins.grants
    assert grants.picked("review", "demo_card", "greet") is None
    assert await container.schedules.list_schedules(agent_id="review") == []
    assert not (container.agents.agent_dir("review") / "skills" / "tea" / "SKILL.md").exists()
    # Taking it back is no change of the next turn.
    assert len((await turn(world, "bot/review", nothing, "好"))["changes"]) == 1


async def test_what_was_changed_again_cannot_be_taken_back(world: dict[str, Any]) -> None:
    http = world["http"]

    async def rename() -> None:
        await http.patch("/api/agents/main", json={"name": "小助", "persona": "一。"})

    got = await turn(world, "bot/main", rename, "改名")
    await http.patch("/api/agents/main", json={"persona": "二。"})
    refused = await http.post(f"/api/setup/changes/{got['changes'][0]['id']}/undo")
    assert refused.status_code == 409 and "指令" in refused.json()["error"]["message"]
    assert (await http.get("/api/agents/main")).json()["name"] == "小助"
    # What the owner changed between two turns is not the Bot's.
    assert len((await turn(world, "bot/main", nothing, "再看看"))["changes"]) == 1
    assert "二。" in told(world)
    # It knows by now how the Bot is.
    await turn(world, "bot/main", nothing, "谢谢")
    assert "二。" not in told(world)


async def test_a_plugin_is_set_up_without_a_word(world: dict[str, Any]) -> None:
    http = world["http"]

    async def act() -> None:
        settings = {"greeting": "你好"}
        done = await http.put("/api/plugins/demo_card/settings", json=settings)
        assert done.status_code == 200, done.text
        assert (await http.post("/api/plugins/demo_card/disable")).status_code == 200

    got = await turn(world, "plugin/demo_card", act)
    assert told(world).startswith("配置「Demo Card Plugin」") and "it works" in told(world)
    entries = (await http.get(f"/api/sessions/{got['session_id']}/entries")).json()["items"]
    assert entries[0]["text"] == "配置「Demo Card Plugin」"
    [change] = got["changes"]
    assert [(f["title"], f["before"], f["after"]) for f in change["fields"]] == [
        ("Greeting", "hi", "你好"),
        ("状态", "已启用", "未启用"),
    ]
    assert (await http.post(f"/api/setup/changes/{change['id']}/undo")).status_code == 200
    plugin = (await http.get("/api/plugins/demo_card")).json()
    assert plugin["enabled"] is True
    settings = (await http.get("/api/plugins/demo_card/settings")).json()
    assert settings["values"]["greeting"] == "hi"


async def test_a_skill_is_changed_and_put_back(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    skill = {"title": "refunds", "description": "How refunds work", "text": "Ask first."}
    assert (await http.post("/api/skills", json=skill)).status_code == 201
    folder = container.agents.data_dir / "skills" / "refunds"

    async def act() -> None:
        (folder / "SKILL.md").write_text("Never.\n")
        (folder / "table.md").write_text("| a |\n")

    got = await turn(world, "skill/shared:refunds", act, "改成从不退")
    assert str(folder) in told(world) and "Ask first." in told(world)
    [change] = got["changes"]
    assert [f["title"] for f in change["fields"]] == ["内容", "table.md"]
    assert (await http.post(f"/api/setup/changes/{change['id']}/undo")).status_code == 200
    assert "Ask first." in (folder / "SKILL.md").read_text()
    assert not (folder / "table.md").exists()

    # One that comes with a plugin can be asked about.
    asked = await turn(world, "skill/plugin:demo_card:demo-guide", nothing, "这是什么")
    assert asked["changes"] == [] and "read-only" in told(world)


async def test_nothing_there_to_set_up(world: dict[str, Any]) -> None:
    http = world["http"]
    for subject in (
        "bot/nobody", "plugin/none", "skill/shared:none", "skill/x", "skill/shared:..",
        "skill/plugin:none:x", "person/ada",
    ):  # fmt: skip
        assert (await http.get(f"/api/setup/{subject}")).status_code == 404, subject
        sent = await http.post(f"/api/setup/{subject}/messages", json={"text": "x"})
        assert sent.status_code == 404, subject
    assert (await http.post("/api/setup/changes/none/undo")).status_code == 404
