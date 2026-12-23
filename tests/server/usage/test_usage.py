"""Usage recording, cumulative worker totals and the daily rollups."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from noeta.core.types import Usage as NoetaUsage

import prakta_sdk
from prakta.db import Database
from prakta.usage import ActorTokens, DayTokens, ModelTokens, ThingTokens, Usage


@pytest.fixture
def usage(db: Database) -> Usage:
    return Usage(db)


def at(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour).astimezone()


async def seed(usage: Usage, today: date) -> None:
    await usage.record_model_reply(
        agent_id="main",
        model="deepseek-v4.1-flash",
        usage=NoetaUsage(uncached=1000, cache_read=500, cache_write=100, output=400, reasoning=50),
        session_id="main",
        at=at(today),
    )
    await usage.record_model_reply(
        agent_id="cs",
        model="deepseek-v4.1-flash",
        usage=NoetaUsage(uncached=3000, output=1000),
        session_id="cs-group",
        thing_id="t502",
        at=at(today),
    )
    await usage.record_worker_usage(
        worker="cc",
        usage=prakta_sdk.Usage(input_tokens=10_000, output_tokens=2_000, model="claude-opus-5-5"),
        session_id="w502",
        run_id="run-1",
        thing_id="t502",
        at=at(today),
    )
    await usage.record(model="deepseek-v4.1-flash", input_tokens=7, agent_id="main", at=at(today))
    await usage.record(
        model="claude-opus-5-5",
        input_tokens=50_000,
        worker="cc",
        session_id="old",
        at=at(today, 0) - timedelta(hours=1),
    )


async def test_today_breakdowns(usage: Usage) -> None:
    today = usage.today()
    await seed(usage, today)

    assert await usage.day_tokens(usage.today()) == 2000 + 4000 + 12_000 + 7
    assert await usage.by_actor(today) == [
        ActorTokens("worker", "cc", 12_000),
        ActorTokens("agent", "cs", 4000),
        ActorTokens("agent", "main", 2007),
    ]
    assert await usage.by_model(today) == [
        ModelTokens("claude-opus-5-5", 12_000, (), ("cc",)),
        ModelTokens("deepseek-v4.1-flash", 6007, ("cs", "main"), ()),
    ]
    assert await usage.by_thing(today) == [
        ThingTokens("w502", "t502", 12_000),
        ThingTokens("cs-group", "t502", 4000),
        ThingTokens("main", "", 2000),
    ]


async def test_report_by_day(usage: Usage) -> None:
    today = usage.today()
    await seed(usage, today)
    await usage.record(model="m", output_tokens=900, agent_id="main", at=at(today - timedelta(2)))

    report = await usage.report(days=3, things=2)

    assert report.day == today
    assert report.by_day == (
        DayTokens(today - timedelta(2), 900),
        DayTokens(today - timedelta(1), 50_000),
        DayTokens(today, 18_007),
    )
    assert [t.session_id for t in report.today_by_thing] == ["w502", "cs-group"]
    assert report.today_rest_tokens == 18_007 - 16_000
    assert report.range_total_tokens == 900 + 50_000 + 18_007
    assert report.today_by_actor[0] == ActorTokens("worker", "cc", 12_000)


async def test_cumulative_worker_totals_count_only_their_growth(usage: Usage, db: Database) -> None:
    today = usage.today()
    for total in (1000, 1000, 2500, 2400):
        await usage.record_worker_usage(
            worker="codex",
            usage=prakta_sdk.Usage(input_tokens=total, model="gpt-5", cumulative=True),
            session_id="w1",
            run_id="run-9",
            at=at(today),
        )

    assert await usage.day_tokens(usage.today()) == 2500
    async with db.transaction() as conn:
        rows = await (
            await conn.execute(
                "SELECT input_tokens FROM prakta.usage_records WHERE run_id = 'run-9' ORDER BY id"
            )
        ).fetchall()
        calls = await (await conn.execute("SELECT sum(calls) FROM prakta.usage_daily")).fetchone()
    assert [r[0] for r in rows] == [1000, 1500]
    assert calls == (0,)

    with pytest.raises(ValueError):
        await usage.record(model="gpt-5", input_tokens=1, cumulative=True)


async def test_per_call_usage_then_the_session_total_counts_once(usage: Usage) -> None:
    today = usage.today()
    for tokens, cumulative in ((300, False), (200, False), (500, True)):
        await usage.record_worker_usage(
            worker="claude_code",
            usage=prakta_sdk.Usage(input_tokens=tokens, cumulative=cumulative),
            session_id="w2",
            run_id="run-2",
            at=at(today),
        )
    # A relay that sends only the session total still gets it counted.
    await usage.record_worker_usage(
        worker="claude_code",
        usage=prakta_sdk.Usage(input_tokens=700, cumulative=True),
        session_id="w3",
        run_id="run-3",
        at=at(today),
    )
    assert await usage.day_tokens(usage.today()) == 1200


async def test_rollup_day_rebuilds_from_raw_records(usage: Usage, db: Database) -> None:
    today = usage.today()
    await seed(usage, today)
    before = await usage.by_actor(today)
    async with db.transaction() as conn:
        await conn.execute("UPDATE prakta.usage_daily SET input_tokens = 0, calls = 99")

    await usage.rollup_day(today)
    await usage.rollup_day(today)

    assert await usage.by_actor(today) == before
    async with db.transaction() as conn:
        calls = await (
            await conn.execute("SELECT sum(calls) FROM prakta.usage_daily WHERE day = %s", (today,))
        ).fetchone()
    assert calls == (4,)


async def test_an_idle_day_is_zero(usage: Usage) -> None:
    today = usage.today()
    assert await usage.day_tokens(usage.today()) == 0
    assert await usage.by_day(today - timedelta(1), today) == [
        DayTokens(today - timedelta(1), 0),
        DayTokens(today, 0),
    ]
    report = await usage.report()
    assert len(report.by_day) == 7
    assert report.today_rest_tokens == 0
