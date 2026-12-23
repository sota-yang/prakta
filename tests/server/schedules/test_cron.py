"""Cron expressions, timezones and the when text, through schedule rows."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from prakta.schedules import Schedules


def at(text: str) -> str:
    return datetime.fromisoformat(text).astimezone(UTC).isoformat()


async def make(schedules: Schedules, **spec: Any) -> dict[str, Any]:
    return await schedules.create({"title": "t", "agent_id": "main", "message": "hi", **spec})


@pytest.mark.parametrize(
    ("expr", "now", "expected"),
    [
        ("0 9 * * *", "2026-12-16T08:30:00+08:00", "2026-12-16T09:00:00+08:00"),
        ("0 9 * * *", "2026-12-16T09:00:00+08:00", "2026-12-17T09:00:00+08:00"),
        ("30 9 * * 1-5", "2026-12-18T10:00:00+08:00", "2026-12-21T09:30:00+08:00"),
        ("0 11 * * wed", "2026-12-16T11:00:00+08:00", "2026-12-23T11:00:00+08:00"),
        ("0 12,18 * * *", "2026-12-16T12:00:00+08:00", "2026-12-16T18:00:00+08:00"),
        ("*/15 * * * *", "2026-12-16T09:07:59+08:00", "2026-12-16T09:15:00+08:00"),
        ("0 0 1 jan *", "2026-12-16T00:00:00+08:00", "2027-01-01T00:00:00+08:00"),
        ("@daily", "2026-12-16T23:59:00+08:00", "2026-12-17T00:00:00+08:00"),
        # Day of month and day of week both restricted: either one matches.
        ("0 8 1 * 1", "2026-12-15T09:00:00+08:00", "2026-12-21T08:00:00+08:00"),
        ("0 0 29 2 *", "2026-12-16T00:00:00+08:00", "2028-02-29T00:00:00+08:00"),
    ],
)
async def test_next_run_on_the_schedule_timezone_wall_clock(
    schedules: Schedules, clock: Any, expr: str, now: str, expected: str
) -> None:
    clock.set(now)
    made = await make(schedules, cron=expr, timezone="Asia/Shanghai")
    assert made["next_run_at"] == at(expected)


async def test_next_run_follows_daylight_saving(schedules: Schedules, clock: Any) -> None:
    clock.set("2026-03-07T15:00:00+00:00")
    made = await make(schedules, cron="0 9 * * *", timezone="America/New_York")
    assert made["next_run_at"] == at("2026-03-08T09:00:00-04:00")
    clock.set("2026-03-06T15:00:00+00:00")
    again = await schedules.set_enabled(made["id"], True)
    assert again["next_run_at"] == at("2026-03-07T09:00:00-05:00")


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ({"cron": "0 9 * *"}, "needs five fields"),
        ({"cron": "60 * * * *"}, "minute: '60' is outside 0-59"),
        ({"cron": "0 9 * * 8"}, "day of week: '8' is outside 0-7"),
        ({"cron": "0 9 * * mon-"}, "is not a number"),
        ({"cron": "*/0 * * * *"}, "minute: bad step"),
        ({"cron": "0 0 31 2 *"}, "never fires"),
        ({"cron": "0 9 * * *", "timezone": "Mars/Olympus"}, "not a known timezone"),
        ({"when": "明天早上"}, "give a cron expression"),
        ({}, "needs a cron expression"),
    ],
)
async def test_bad_times_say_what_is_wrong(
    schedules: Schedules, spec: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        await make(schedules, **spec)


@pytest.mark.parametrize(
    ("expr", "text"),
    [
        ("0 9 * * *", "每天 09:00"),
        ("0 12,18 * * *", "每天 12:00、18:00"),
        ("30 9 * * 1-5", "工作日 09:30"),
        ("0 11 * * 3", "每周三 11:00"),
        ("0 4 * * *", "每天 04:00"),
        ("0 9 1 * *", "每月 1 日 09:00"),
    ],
)
async def test_when_text_round_trips(schedules: Schedules, expr: str, text: str) -> None:
    assert (await make(schedules, cron=expr))["when"] == text
    assert (await make(schedules, when=text))["cron"] == expr


@pytest.mark.parametrize(
    ("expr", "text"),
    [
        ("*/5 * * * *", "每 5 分钟"),
        ("0 * * * *", "每小时"),
        ("5 4 * 6 *", "5 4 * 6 *"),
    ],
)
async def test_other_expressions_describe_themselves(
    schedules: Schedules, expr: str, text: str
) -> None:
    assert (await make(schedules, cron=expr))["when"] == text
