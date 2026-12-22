"""Step 5 (extras): plugins, schedules, market, usage."""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from prakta_demo import agents, extras, setup
from prakta_demo.world import Seed

SHANGHAI = ZoneInfo("Asia/Shanghai")

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def seeded(seed: Seed) -> Seed:
    await setup.seed(seed)
    await agents.seed(seed)
    await extras.seed(seed)
    return seed


async def test_enabled_plugins_match_world_except_own_accounts(seeded: Seed) -> None:
    installed = {p["id"]: p for p in await seeded.container.plugins.list_installed()}
    enabled = {name for name, p in installed.items() if p.get("enabled")}
    # World-enabled real plugins.
    for name in (
        "telegram",
        "feishu",
        "noeta_worker",
        "claude_code",
        "codex",
        "github_prs",
        "news",
    ):
        assert name in enabled, name
    # Privacy deviation: own-account channels stay off despite the world.
    assert "telegram_own" not in enabled
    assert "feishu_own" not in enabled
    # Workers block saw the enabled workers.
    workers = {w["name"] for w in await seeded.container.workers.list_workers()}
    assert {"claude_code", "codex", "noeta"} <= workers


async def test_six_schedules_with_world_titles(seeded: Seed) -> None:
    schedules = await seeded.container.schedules.list_schedules()
    world_titles = [str(s["title"]) for s in seeded.world["schedules"]]
    assert len(schedules) == 7
    assert set(world_titles) <= {str(s["title"]) for s in schedules}
    assert "Watch GitHub PR checks" in {str(s["title"]) for s in schedules}
    by_world = {str(item["id"]): seeded.ids[str(item["id"])] for item in seeded.world["schedules"]}
    for world_id, real_id in by_world.items():
        assert real_id, world_id
        got = await seeded.container.schedules.get(real_id)
        assert got["title"] == next(
            item["title"] for item in seeded.world["schedules"] if item["id"] == world_id
        )
    # The multi-time schedule keeps both hours.
    worth = await seeded.container.schedules.get(by_world["sch-worth-reading"])
    assert worth["cron"] == "0 12,18 * * *"
    memory = await seeded.container.schedules.get(by_world["sch-memory-tidy"])
    assert memory["kind"] == "job"
    assert memory["plugin_id"] == "memory_tidy"


async def test_local_market_lists_eight_entries(seeded: Seed) -> None:
    markets = await seeded.container.plugins.list_markets()
    assert len(markets) == 1
    assert markets[0]["name"] == "prakta-plugins"
    entries = await seeded.container.plugins.list_market_entries()
    assert len(entries) == 8
    # Market plugin slugs are the world's stable market ids (m-slack etc.);
    # the Chinese display names are the entries' ``name`` (manifest title).
    world_ids = {str(e["id"]) for e in seeded.world["plugins_market"]}
    assert {e["plugin"] for e in entries} == world_ids
    assert {e["name"] for e in entries} == {str(e["name"]) for e in seeded.world["plugins_market"]}
    assert all(not e.get("error") for e in entries)


def _world_today(seeded: Seed):
    return seeded.now.astimezone(SHANGHAI).date()


async def test_usage_daily_totals_match_world(seeded: Seed) -> None:
    usage = seeded.container.usage
    today = _world_today(seeded)
    days = await usage.by_day(today - timedelta(days=6), today)
    world_rows = seeded.world["usage"]["by_day"]
    assert len(days) == 7
    for day, world_row in zip(days, world_rows, strict=True):
        expected = int(world_row["tokens"])
        assert abs(day.tokens - expected) <= expected * 0.01
        assert day.day.isoformat() == world_row["date"]


async def test_usage_today_actors_order_and_split(seeded: Seed) -> None:
    usage = seeded.container.usage
    today = _world_today(seeded)
    actors = await usage.by_actor(today)
    # cc maps to the claude_code worker and is the largest today.
    assert actors[0].kind == "worker"
    assert actors[0].id == "claude_code"
    assert actors[0].tokens == 1_180_000
    by_id = {(a.kind, a.id): a.tokens for a in actors}
    assert by_id[("worker", "codex")] == 30_000
    assert by_id[("agent", "main")] == 310_000
    assert by_id[("agent", "cs")] == 190_000
    assert by_id[("agent", "work")] == 80_000
    assert by_id[("agent", "review")] == 50_000
    models = {m.model: m.tokens for m in await usage.by_model(today)}
    assert models["claude-opus-5-5"] == 1_180_000
    assert models["deepseek-v4.1-flash"] == 630_000
    assert models["codex-default"] == 30_000


async def test_usage_things_use_mapped_world_session_ids(seed: Seed) -> None:
    await setup.seed(seed)
    await agents.seed(seed)
    # Simulate the work step having mapped the world worker sessions.
    seed.ids["wrewrite"] = "sess-real-rewrite"
    seed.ids["wnoeta"] = "sess-real-noeta"
    seed.ids["w502"] = "sess-real-502"
    seed.ids["trewrite"] = "thing-real-rewrite"
    seed.ids["tnoeta"] = "thing-real-noeta"
    seed.ids["t502"] = "thing-real-502"
    await extras.seed_usage(seed)
    today = _world_today(seed)
    things = await seed.container.usage.by_thing(today)
    by_session = {t.session_id: t for t in things}
    assert "sess-real-rewrite" in by_session
    assert by_session["sess-real-rewrite"].thing_id == "thing-real-rewrite"
    assert "sess-real-502" in by_session
    assert by_session["sess-real-502"].thing_id == "thing-real-502"
    assert "main" in by_session
    assert by_session["main"].tokens == 90_000
