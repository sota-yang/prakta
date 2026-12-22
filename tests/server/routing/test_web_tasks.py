# ruff: noqa: RUF001
"""Web tasks: many independent owner task conversations per agent, alongside
the single permanent owner DM."""

from __future__ import annotations

from .conftest import World


async def test_task_title_uses_first_line_and_cuts(world: World) -> None:
    first = await world.routing.start_web_task("只看第一行\n第二行", agent_id="cs")
    conv = await world.routing.conversation(first.conversation_id)
    assert conv["place"]["title"] == "只看第一行"

    cut = await world.routing.start_web_task("字" * 60, agent_id="cs")
    conv = await world.routing.conversation(cut.conversation_id)
    assert conv["place"]["title"].endswith("…")
    assert len(conv["place"]["title"]) == 41  # 40 code points + ellipsis


async def test_each_web_task_is_a_distinct_titled_conversation(world: World) -> None:
    first = await world.routing.start_web_task("修一下登录", agent_id="cs")
    second = await world.routing.start_web_task("另一件事：加导出", agent_id="cs")

    assert first.conversation_id != second.conversation_id
    assert first.conversation_id.startswith("task-cs-")
    assert second.conversation_id.startswith("task-cs-")

    convs = {c["id"]: c for c in await world.routing.conversations(agent_id="cs")}
    a, b = convs[first.conversation_id], convs[second.conversation_id]
    assert a["place_kind"] == "web_task"
    assert b["place_kind"] == "web_task"
    assert a["place"]["title"] == "修一下登录"
    assert b["place"]["title"] == "另一件事：加导出"
    assert a["kind"] == "dm" and a["place"]["kind"] == "web"

    # The permanent owner DM is a separate conversation and is untouched.
    dm = await world.routing.owner_message("dm 里的话", agent_id="cs")
    assert dm.conversation_id == "dm-cs"
    assert dm.conversation_id not in (first.conversation_id, second.conversation_id)
    dm_row = next(c for c in await world.routing.conversations(agent_id="cs") if c["id"] == "dm-cs")
    assert dm_row["place_kind"] == "owner_dm"


async def test_web_tasks_are_owner_only_and_run(world: World) -> None:
    delivery = await world.routing.start_web_task("跑个任务", agent_id="main")
    assert not world.routing.is_outsider(delivery.conversation_id)
    await world.settle()
    conv = await world.routing.conversation(delivery.conversation_id)
    assert conv["place_kind"] == "web_task"
    assert conv["current_task_id"]
