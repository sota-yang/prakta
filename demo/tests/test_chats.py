"""Step 4 (chats): world conversations replayed through routing, noeta and
the replaying workers."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from prakta_demo import agents, chats, extras, projects, setup
from prakta_demo.replay import MODEL
from prakta_demo.world import Seed

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def seeded(live_seed: Seed) -> Seed:
    for step in (setup, agents, projects, extras, chats):
        await step.seed(live_seed)
    return live_seed


async def _texts(seed: Seed, world_id: str) -> list[str]:
    page = await seed.container.sessions.entry_page(seed.ids[world_id])
    return [str(e.get("text") or "") for e in page["items"]]


def _index(texts: list[str], needle: str) -> int:
    return next(i for i, t in enumerate(texts) if needle in t)


async def test_the_502_group_runs_the_fix_and_the_review(seeded: Seed) -> None:
    texts = await _texts(seeded, "cs-group")
    assert _index(texts, "调用一直报 502") < _index(texts, "收到，在查了。")
    assert _index(texts, "收到，在查了。") < _index(texts, "找到原因了")
    sessions = await seeded.container.workers.list_sessions()
    by_worker = {s["worker"]: s for s in sessions if s["branch"] == "fix-502"}
    assert set(by_worker) == {"claude_code", "codex"}
    assert by_worker["codex"]["read_only"] is True
    assert not MODEL.errors
    assert MODEL.pending() == 0


async def test_the_502_ask_carries_the_card(seeded: Seed) -> None:
    asks = await seeded.container.asks.sync()
    questions = {a["question"]: a for a in asks if a["state"] == "open"}
    a502: dict[str, Any] = questions["合并 PR #41 并部署？"]
    assert [o["label"] for o in a502["options"]] == ["合并并部署", "先不合"]
    assert [f["label"] for f in a502["facts"]] == ["问题", "怎么改", "影响"]
    assert a502["extra_actions"][0]["label"] == "查看变更"
    jia = questions["这样回客户甲？"]
    assert jia["draft"].startswith("能来。")
    assert jia["quote"]["from"] == "客户甲"


async def test_the_assistant_dm_holds_the_brief_and_the_relay(seeded: Seed) -> None:
    texts = await _texts(seeded, "main")
    assert _index(texts, "早报") < _index(texts, "第 3 条细说下")
    assert _index(texts, "502 那个修得怎么样了") < _index(texts, "修好了，在等你合")
    sends = await seeded.container.routing.sends(seeded.ids["cs-group"])
    assert any("收到，在查了。" in str(s["text"]) for s in sends)


async def test_things_carry_the_world_titles(seeded: Seed) -> None:
    from prakta_demo import work

    await work.seed(seeded)

    async def titles() -> dict[str, str]:
        return {t["title"]: t["status"] for t in await seeded.container.things.list_things()}

    # Thing status is derived by the sessions bridge after the ask lands;
    # under a full gate run the poll can lag the seed call.
    expected = {"修 502": "waiting", "回客户甲": "waiting", "搭新服务的骨架": "running"}
    for _ in range(100):
        current = await titles()
        if all(current.get(k) == v for k, v in expected.items()):
            break
        await asyncio.sleep(0.1)
    titles_now = await titles()
    assert titles_now.get("修 502") == "waiting"
    assert titles_now.get("回客户甲") == "waiting"
    assert titles_now.get("搭新服务的骨架") == "running"
    # The user2 chat only answers in the chat, so it opens no thing.
    assert "回 @user2 额度怎么重置" not in titles_now


async def test_the_tree_lists_each_agents_chats(seeded: Seed) -> None:
    tree = await seeded.container.sessions.tree()
    cs = next(a for a in tree["agents"] if a["agent"]["id"] == "cs")
    shown = cs["sessions"][: len(cs["sessions"]) - cs["overflow_count"]]
    assert "群「relaydesk 用户群」" in [s["title"] for s in shown]


async def test_history_lands_on_the_world_timeline(seeded: Seed) -> None:
    from prakta_demo import clock, work

    await work.seed(seeded)
    await clock.seed(seeded)
    overview = await seeded.container.sessions.overview()
    # The world's older chats (dated in November) no longer count as today's.
    assert sum(c["count"] for c in overview["conversations_today"]) < 25
    running = {r["title"]: r for r in overview["running"]}
    assert "回 @user2 额度怎么重置" in running or any("user2" in t for t in running)
    # What people and Bots said reads in the order it was sent.
    page = await seeded.container.sessions.entry_page(seeded.ids["cs-group"])
    said = [e["at"] for e in page["items"] if e["kind"] == "message"]
    assert said == sorted(said)
    # One chat has something new, whatever the hour the world was seeded at.
    tree = await seeded.container.sessions.tree()
    assert [a["agent"]["id"] for a in tree["agents"] if a["dm_unread"]] == ["main"]
