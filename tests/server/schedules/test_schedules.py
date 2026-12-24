# ruff: noqa: RUF001
"""Schedules fire both kinds (a message to an agent, a plugin job) on a fake
clock; plugin jobs bring their schedules; the ticker runs them."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

import prakta_sdk
from prakta.schedules import Schedules


class Tidy(prakta_sdk.Job):
    name = "tidy"
    title = "Tidy memory"
    default_schedule = "0 4 * * *"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.runs: list[prakta_sdk.PluginContext] = []

    async def run(self, ctx: Any) -> None:
        self.runs.append(ctx)
        if self.fail:
            raise RuntimeError("the job broke")
        await ctx.message_agent(ctx.settings["prompt"])


async def test_a_message_schedule_fires_at_its_time(
    schedules: Schedules, clock: Any, routing: Any
) -> None:
    clock.set("2026-12-16T08:30:00+08:00")
    made = await schedules.create(
        {
            "title": "Morning brief",
            "agent_id": "main",
            "message": "brief me",
            "when": "每天 09:00",
            "session_id": "main",
        }
    )
    assert made["kind"] == "message" and made["active"] is True
    assert made["next_run_at"] == "2026-12-16T01:00:00+00:00"

    clock.set("2026-12-16T08:59:59+08:00")
    assert await schedules.due() == []
    assert await schedules.run_due() == 0

    clock.set("2026-12-16T09:00:30+08:00")
    assert [s["id"] for s in await schedules.due()] == [made["id"]]
    assert await schedules.run_due() == 1
    assert routing.sent == [
        {
            "schedule_id": made["id"],
            "agent_id": "main",
            "text": "brief me",
            "session_id": "main",
            "title": "Morning brief",
            "note": "",
        }
    ]
    after = await schedules.get(made["id"])
    assert after["last_status"] == "ok" and after["last_result"] == "sent"
    assert after["last_run_at"] == "2026-12-16T01:00:30+00:00"
    assert after["next_run_at"] == "2026-12-17T01:00:00+00:00"
    assert after["session_ids"] == ["main"]
    assert await schedules.run_due() == 0


async def test_a_missed_window_fires_once(schedules: Schedules, clock: Any, routing: Any) -> None:
    clock.set("2026-12-16T00:00:00+08:00")
    made = await schedules.create(
        {"title": "t", "agent_id": "work", "message": "tick", "cron": "0 * * * *"}
    )
    clock.set("2026-12-16T05:20:00+08:00")
    assert await schedules.run_due() == 1
    assert len(routing.sent) == 1
    assert routing.sent[0]["session_id"] == ""
    after = await schedules.get(made["id"])
    assert after["next_run_at"] == "2026-12-15T22:00:00+00:00"
    assert after["session_ids"] == [f"job-{made['id']}"]


async def test_a_plugin_job_brings_its_schedule_and_messages_through_routing(
    schedules: Schedules, clock: Any, routing: Any, plugins: Any
) -> None:
    job = Tidy()
    plugins.add("memory_tidy", job)
    clock.set("2026-12-16T03:00:00+08:00")
    await schedules.start()

    (made,) = await schedules.list_schedules(plugin_name="memory_tidy")
    assert made["id"] == "job:memory_tidy:tidy"
    assert (made["kind"], made["job"], made["title"], made["when"]) == (
        "job",
        "tidy",
        "Tidy memory",
        "每天 04:00",
    )
    assert made["agent_id"] == "main" and made["timezone"] == "Asia/Shanghai"
    assert made["next_run_at"] == "2026-12-15T20:00:00+00:00"
    assert [s["id"] for s in await schedules.list_schedules(agent_id="main")] == [made["id"]]
    assert await schedules.list_schedules(agent_id="work") == []

    await schedules.stop()
    clock.set("2026-12-16T04:00:00+08:00")
    assert await schedules.run_due() == 1
    (ctx,) = job.runs
    assert ctx.name == "memory_tidy"
    assert routing.sent == [
        {
            "schedule_id": made["id"],
            "agent_id": "main",
            "text": "memory_tidy prompt",
            "session_id": "",
            "title": made["title"],
            "note": "",
        }
    ]
    after = await schedules.get(made["id"])
    assert after["last_status"] == "ok"
    assert after["last_result"] == "sent 1 message(s)"
    assert after["session_ids"] == [f"job-{made['id']}"]

    # The owner's edit to a job schedule survives the next sync.
    await schedules.update(made["id"], {"cron": "30 23 * * *", "agent_id": "review"})
    await plugins.changed()
    edited = await schedules.get(made["id"])
    assert (edited["cron"], edited["agent_id"]) == ("30 23 * * *", "review")


async def test_failing_and_disabled_jobs(
    schedules: Schedules, clock: Any, routing: Any, plugins: Any
) -> None:
    plugins.add("memory_tidy", Tidy(fail=True))
    clock.set("2026-12-16T03:00:00+08:00")
    await plugins.changed()
    schedule_id = "job:memory_tidy:tidy"

    clock.set("2026-12-16T04:00:00+08:00")
    assert await schedules.run_due() == 1
    failed = await schedules.get(schedule_id)
    assert failed["last_status"] == "error"
    assert failed["last_error"] == "RuntimeError: the job broke"
    assert routing.sent == []

    # Disabled plugin: the schedule is skipped and moves on.
    plugins.active.clear()
    assert (await schedules.get(schedule_id))["active"] is False
    clock.set("2026-12-17T04:00:00+08:00")
    assert await schedules.run_due() == 0
    skipped = await schedules.get(schedule_id)
    assert skipped["last_result"] == "skipped: plugin memory_tidy is off"
    assert skipped["next_run_at"] == "2026-12-17T20:00:00+00:00"
    assert skipped["last_status"] == "error"  # the last real run

    # Uninstalled: its schedule goes too.
    plugins.installed.clear()
    await plugins.changed()
    with pytest.raises(KeyError):
        await schedules.get(schedule_id)


async def test_edit_disable_delete_and_run_now(
    schedules: Schedules, clock: Any, routing: Any
) -> None:
    clock.set("2026-12-16T08:00:00+08:00")
    made = await schedules.create(
        {"title": "Review", "agent_id": "review", "message": "look", "cron": "0 11 * * 3"}
    )
    off = await schedules.set_enabled(made["id"], False)
    assert off["enabled"] is False and off["next_run_at"] is None
    clock.set("2026-12-30T12:00:00+08:00")
    assert await schedules.run_due() == 0

    on = await schedules.set_enabled(made["id"], True)
    assert on["next_run_at"] == "2027-01-06T03:00:00+00:00"
    edited = await schedules.update(made["id"], {"title": "Weekly", "message": "look again"})
    assert (edited["title"], edited["message"]) == ("Weekly", "look again")

    ran = await schedules.run_now(made["id"])
    assert ran["last_status"] == "ok"
    assert ran["next_run_at"] == "2027-01-06T03:00:00+00:00"
    assert routing.sent[-1]["text"] == "look again"

    with pytest.raises(ValueError, match="needs a message"):
        await schedules.update(made["id"], {"message": ""})
    with pytest.raises(ValueError, match="needs a message to send"):
        await schedules.create({"title": "x", "agent_id": "main", "cron": "* * * * *"})
    with pytest.raises(ValueError, match="needs an agent_id"):
        await schedules.create({"title": "x", "message": "m", "cron": "* * * * *"})

    await schedules.delete(made["id"])
    assert await schedules.list_schedules() == []
    with pytest.raises(KeyError):
        await schedules.delete(made["id"])


async def test_builtin_review_seed_targets_the_reviewer_dm(
    schedules: Schedules,
) -> None:
    created = await schedules.seed_builtin(["review"])
    assert created == ["sch-weekly-review"]
    [weekly] = await schedules.list_schedules(agent_id="review")
    assert weekly["session_id"] == "dm-review"

    await schedules.update(weekly["id"], {"session_id": "owner-chat"})
    await schedules.seed_builtin(["review"])
    assert (await schedules.get(weekly["id"]))["session_id"] == "owner-chat"


async def test_schedules_follow_the_owner_to_another_time_zone(
    schedules: Schedules, clock: Any
) -> None:
    clock.set("2026-12-16T00:00:00+00:00")
    await schedules.move_timezone("Asia/Shanghai")
    spec = {"title": "t", "agent_id": "main", "message": "ping", "cron": "0 9 * * *"}
    mine = await schedules.create(spec)
    fixed = await schedules.create({**spec, "timezone": "Asia/Tokyo"})
    assert mine["next_run_at"] == "2026-12-16T01:00:00+00:00"

    await schedules.move_timezone("Europe/Berlin")

    assert (await schedules.get(mine["id"]))["next_run_at"] == "2026-12-16T08:00:00+00:00"
    assert (await schedules.get(fixed["id"]))["timezone"] == "Asia/Tokyo"
    assert (await schedules.create(spec))["timezone"] == "Europe/Berlin"


async def test_the_ticker_fires_due_schedules(
    schedules: Schedules, clock: Any, routing: Any
) -> None:
    clock.set("2026-12-16T08:59:00+08:00")
    await schedules.create(
        {"title": "t", "agent_id": "main", "message": "ping", "cron": "0 9 * * *"}
    )
    await schedules.start()
    clock.set("2026-12-16T09:00:00+08:00")
    for _ in range(200):
        if routing.sent:
            break
        await asyncio.sleep(0.01)
    await schedules.stop()
    assert [s["text"] for s in routing.sent] == ["ping"]


async def rule(schedules: Schedules, plugins: Any, **more: Any) -> dict[str, Any]:
    plugins.reported.append({"id": "github.checks_failed", "title": "Checks failed"})
    return await schedules.create(
        {
            "title": "Fix it",
            "agent_id": "main",
            "message": "find the cause",
            "event": "github.checks_failed",
            **more,
        }
    )


async def test_an_event_rule_opens_a_task_for_each_occurrence(
    schedules: Schedules, plugins: Any, routing: Any
) -> None:
    made = await rule(schedules, plugins)
    assert (made["kind"], made["when"], made["plugin_id"]) == ("event", "Checks failed", "github")
    assert made["next_run_at"] is None and made["active"] is True

    await plugins.report("github.checks_failed", "pr1", "PR 7: tests\nred", repo="shop\nx", url="")
    await plugins.report("github.other", "x")
    assert [s["text"] for s in routing.sent] == [
        "find the cause\n\nChecks failed：\n> PR 7: tests\n> red\n> repo: shop\n> x"
    ]
    await asyncio.gather(
        plugins.report("github.checks_failed", "pr2", "two"),
        plugins.report("github.checks_failed", "pr3", "three"),
    )
    after = await schedules.get(made["id"])
    assert (after["last_status"], after["last_error"]) == ("ok", None)
    assert sorted(after["session_ids"]) == ["task-1", "task-2", "task-3"]

    await schedules.set_enabled(made["id"], False)
    await plugins.report("github.checks_failed", "pr4")
    assert len(routing.sent) == 3
    # Its plugin went away: the rule stays, and says it is not at work.
    plugins.reported.clear()
    assert (await schedules.get(made["id"]))["active"] is False


async def test_an_event_rule_stops_at_twenty_an_hour(
    schedules: Schedules, plugins: Any, routing: Any, clock: Any
) -> None:
    made = await rule(schedules, plugins)
    for n in range(22):
        await plugins.report("github.checks_failed", f"pr{n}")
    assert len(routing.sent) == 20
    assert "20 times" in (await schedules.get(made["id"]))["last_error"]
    clock.now += timedelta(minutes=61)
    await plugins.report("github.checks_failed", "later")
    assert len(routing.sent) == 21
    assert (await schedules.get(made["id"]))["last_status"] == "ok"


async def test_a_paused_bot_does_nothing_on_its_own_and_a_deleted_one_leaves_its_jobs(
    schedules: Schedules, plugins: Any, routing: Any, clock: Any
) -> None:
    plugins.add("memory_tidy", Tidy())
    clock.set("2026-12-16T08:59:00+08:00")
    await schedules.sync_jobs()
    job = "job:memory_tidy:tidy"
    await schedules.update(job, {"agent_id": "cs"})
    event = await rule(schedules, plugins, agent_id="cs")
    daily = await schedules.create(
        {"title": "t", "agent_id": "cs", "message": "ping", "cron": "0 9 * * *"}
    )
    routing.on_hold.add("cs")
    clock.set("2026-12-16T09:00:00+08:00")
    assert await schedules.run_due() == 0
    await plugins.report("github.checks_failed", "pr1")
    assert routing.sent == []
    after = await schedules.get(daily["id"])
    assert after["last_result"] == "skipped: the Bot is paused"
    assert after["next_run_at"] == "2026-12-17T01:00:00+00:00"

    await schedules.give_up_agent("cs")
    assert [(s["id"], s["agent_id"]) for s in await schedules.list_schedules()] == [(job, "main")]
    with pytest.raises(KeyError):
        await schedules.get(event["id"])


async def test_what_an_event_rule_needs(schedules: Schedules, plugins: Any) -> None:
    made = await rule(schedules, plugins)
    for wrong in (
        {"event": "github.nope"},
        {"cron": "0 9 * * *"},
        {"message": ""},
        {"plugin_id": "github", "job": "watch"},
    ):
        with pytest.raises(ValueError):
            await rule(schedules, plugins, **wrong)
    with pytest.raises(ValueError):
        await schedules.update(made["id"], {"cron": "0 9 * * *"})
    with pytest.raises(ValueError):
        await schedules.run_now(made["id"])


async def test_a_run_cut_off_by_a_restart_is_marked_and_the_block_starts(
    schedules: Schedules,
) -> None:
    made = await schedules.create(
        {"title": "x", "agent_id": "main", "message": "x", "cron": "0 9 * * *"}
    )
    async with schedules.db.transaction() as conn:
        await conn.execute("UPDATE prakta.schedules SET last_status = 'running'")
    await schedules.start()
    assert (await schedules.get(made["id"]))["last_status"] == "interrupted"
