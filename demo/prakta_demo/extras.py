"""Demo seed: plugins, schedules, local plugin market, usage rows."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from prakta.schedules import cron as schedule_cron

if TYPE_CHECKING:
    from prakta_demo.world import Seed

TIMEZONE = "Asia/Shanghai"

# World ``brought_by_plugin`` text -> real plugin name (None = not a real plugin).
BROUGHT_BY_PLUGIN: dict[str, str] = {
    "news": "news",
    "memory (Prakta itself)": "memory_tidy",
}

# Short Chinese instruction for each world message schedule, derived from title.
SCHEDULE_MESSAGES: dict[str, str] = {
    "sch-morning-brief": "汇总过去半天值得关注的资讯，挑几条写成早报发给我。",
    "sch-duty-tickets": "检查值班群里的新工单，按优先级跟进并回复处理进展。",
    "sch-weekly-review": "回看本周各 agent 的对话和代码改动，总结问题与改进建议。",
    "sch-worth-reading": "从最近的资讯和文章里挑几条值得我看的，每条附一句推荐理由。",
    "sch-relaydesk-daily": "汇总 relaydesk 今天的请求量、错误和 502 情况，写一份日报。",
}

_WEEKDAYS = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "日": "0", "天": "0"}
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")


def cron_for_when(when_text: str) -> str:
    """The world's Chinese ``when`` text as a cron expression.

    Uses the real parser; falls back to a small mapper for shapes it rejects
    (the fallback keeps the same minute for every listed time).
    """
    try:
        return schedule_cron.from_description(when_text)
    except ValueError:
        pass
    times = _TIME_RE.findall(when_text)
    if not times:
        raise ValueError(f"cannot map schedule when {when_text!r} to cron") from None
    minutes = {int(m) for _, m in times}
    if len(minutes) != 1:
        # Different minutes cannot share one five-field expression; keep the
        # first minute rather than dropping the schedule.
        minute = int(times[0][1])
    else:
        minute = minutes.pop()
    hours = ",".join(str(int(h)) for h, _ in times)
    if when_text.startswith("每天"):
        weekday = "*"
    elif when_text.startswith("工作日"):
        weekday = "1-5"
    else:
        match = re.search(r"每周([日一二三四五六天])", when_text)
        weekday = _WEEKDAYS.get(match.group(1), "*") if match else "*"
    return f"{minute} {hours} * * {weekday}"


# World plugin ids -> real bundled plugin names. World ids without a real
# plugin (acp/fsdoc/search/mcp) are omitted on purpose.
PLUGIN_NAMES: dict[str, str] = {
    "tg": "telegram",
    "tg-own": "telegram_own",
    "fs": "feishu",
    "fs-own": "feishu_own",
    "noeta": "noeta_worker",
    "cc": "claude_code",
    "codex": "codex",
    "gh": "github_prs",
    "news": "news",
}

# Privacy: the "own account" channels would reach the owner's real accounts
# when the served demo runs, so they stay disabled even though the world shows
# them connected.
PRIVACY_DISABLED = {"telegram_own", "feishu_own"}


async def seed_plugins(seed: Seed) -> None:
    """Match the world's plugin enabled state, then rediscover workers."""
    for entry in seed.world["plugins_installed"]:
        name = PLUGIN_NAMES.get(str(entry["id"]))
        if name is None:
            continue
        should_enable = bool(entry.get("enabled")) and name not in PRIVACY_DISABLED
        if should_enable:
            await seed.container.plugins.enable(name)
        else:
            await seed.container.plugins.disable(name)
    await seed.container.workers.discover()


async def _create_message_schedule(seed: Seed, item: dict[str, Any]) -> str:
    """Create one agent-message schedule from a world row; retry with a
    hand-mapped cron if the Chinese ``when`` text cannot be parsed."""
    schedules = seed.container.schedules
    spec: dict[str, Any] = {
        "title": str(item["title"]),
        "agent_id": str(item["agent_id"]),
        "when": str(item["when"]),
        "message": SCHEDULE_MESSAGES.get(str(item["id"]), str(item["title"])),
        "timezone": TIMEZONE,
    }
    try:
        view = await schedules.create(spec)
    except ValueError:
        spec.pop("when")
        spec["cron"] = cron_for_when(str(item["when"]))
        view = await schedules.create(spec)
    return str(view["id"])


async def seed_schedules(seed: Seed) -> None:
    """Sync plugin-job schedules, then create/update the six world schedules."""
    schedules = seed.container.schedules
    await schedules.sync_jobs()
    synced: dict[str, dict[str, Any]] = {}
    for row in await schedules.list_schedules():
        plugin = str(row.get("plugin_id") or "")
        if plugin and plugin not in synced:
            synced[plugin] = row

    for item in seed.world["schedules"]:
        world_id = str(item["id"])
        brought = str(item.get("brought_by_plugin") or "")
        plugin_name = BROUGHT_BY_PLUGIN.get(brought, "")
        job_row = synced.get(plugin_name) if plugin_name else None
        builtin = next((r for r in await schedules.list_schedules() if r["id"] == world_id), None)
        if builtin is not None:
            # Prakta brings this one itself (the weekly review): align it.
            view = await schedules.update(
                world_id,
                {
                    "title": str(item["title"]),
                    "when": str(item["when"]),
                    "timezone": TIMEZONE,
                    "message": SCHEDULE_MESSAGES.get(world_id, str(item["title"])),
                },
            )
            seed.ids[world_id] = str(view["id"])
        elif job_row is not None:
            # A real plugin job already owns this schedule; align its title
            # and time with the world rather than creating a duplicate.
            view = await schedules.update(
                str(job_row["id"]),
                {
                    "title": str(item["title"]),
                    "when": str(item["when"]),
                    "timezone": TIMEZONE,
                },
            )
            seed.ids[world_id] = str(view["id"])
        else:
            # No synced job (the news plugin ships a card only): seed the
            # world schedule as the agent message it represents in the demo.
            seed.ids[world_id] = await _create_message_schedule(seed, item)


MARKET_KINDS: dict[str, str] = {
    "渠道": "channel",
    "Worker": "worker",
    "连接": "connection",
    "首页卡片": "connection",
    "能力": "capability",
}

GIT_IDENTITY = ["-c", "user.name=Prakta Demo", "-c", "user.email=demo@prakta.local"]


def _git(args: list[str], cwd: Path) -> None:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {cwd}: {result.stderr.strip()}")


async def seed_market(seed: Seed) -> dict[str, Any]:
    """Build a local git marketplace with the eight world market entries and add it."""
    market_dir = seed.home / "demo-market"
    plugins_dir = market_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    listing_plugins: list[dict[str, Any]] = []
    for entry in seed.world["plugins_market"]:
        plugin_id = str(entry["id"])  # e.g. m-slack: already a valid plugin name
        source = f"./plugins/{plugin_id}"
        plugin_dir = plugins_dir / plugin_id
        manifest_dir = plugin_dir / ".noeta-plugin"
        manifest_dir.mkdir(parents=True, exist_ok=True)
        kind = MARKET_KINDS.get(str(entry.get("kind")), "capability")
        manifest = {
            "name": plugin_id,
            "title": str(entry["name"]),
            "version": str(entry.get("version") or "0.1.0"),
            "description": str(entry.get("desc") or entry.get("description") or ""),
            "icon": str(entry.get("icon") or "doc"),
            "kind": kind,
            "api": 2,
        }
        (manifest_dir / "plugin.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        listing_plugins.append(
            {
                "name": plugin_id,
                "description": manifest["description"],
                "version": manifest["version"],
                "source": source,
                "category": kind,
            }
        )
    marketplace = {
        "name": "prakta-plugins",
        "metadata": {"pluginRoot": "./plugins"},
        "plugins": listing_plugins,
    }
    claude_dir = market_dir / ".claude-plugin"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / "marketplace.json").write_text(
        json.dumps(marketplace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _git(["init", "-q", "-b", "main"], market_dir)
    _git(["add", "-A"], market_dir)
    _git([*GIT_IDENTITY, "commit", "-q", "-m", "Demo marketplace with eight entries"], market_dir)
    market = await seed.container.plugins.add_market(str(market_dir))
    seed.ids["market"] = str(market["id"])
    return market


def _largest_remainder(total: int, weights: list[int]) -> list[int]:
    """Split ``total`` into integer parts proportional to ``weights`` that sum exactly."""
    weight_sum = sum(weights)
    raw = [total * w / weight_sum for w in weights]
    parts = [int(value) for value in raw]
    remainder = total - sum(parts)
    order = sorted(range(len(weights)), key=lambda i: raw[i] - parts[i], reverse=True)
    for i in order[:remainder]:
        parts[i] += 1
    return parts


async def seed_usage(seed: Seed) -> None:
    """Record the world's seven daily totals and today's actor/split rows.

    Every recorded token belongs to exactly one actor row, so by_day,
    by_actor and by_model agree. The world's top-thing figures are not a
    coherent subset of its actor totals (the three cc thing sessions sum to
    127 万 against a 118 万 cc actor total), so the cc sessions are split
    proportionally inside the cc total while keeping the world order/ids.
    """
    usage = seed.container.usage
    tz = ZoneInfo(TIMEZONE)
    world_usage = seed.world["usage"]
    # The world's "today" is fixed in its clock metadata; the instance runs
    # on the real calendar, so shift every world day onto it (12-16 -> today).
    world_now = datetime.fromisoformat(str(seed.world["_meta"]["clock"]["now"]))
    world_today = world_now.astimezone(tz).date()
    today = seed.now.astimezone(tz).date()
    day_shift = (today - world_today).days

    def shifted(day: date) -> date:
        return day + timedelta(days=day_shift)

    def at_on(day: date, hour: int, minute: int) -> datetime:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)

    async def record(
        *,
        tokens: int,
        model: str,
        agent_id: str = "",
        worker: str = "",
        session_id: str = "",
        thing_id: str = "",
        at: datetime,
    ) -> None:
        # Split into input/output so the rows look like real traffic; the
        # two parts sum back to ``tokens`` exactly.
        input_tokens = round(tokens * 0.7)
        await usage.record(
            model=model,
            input_tokens=input_tokens,
            output_tokens=tokens - input_tokens,
            agent_id=agent_id,
            worker=worker,
            session_id=session_id,
            thing_id=thing_id,
            at=at,
        )

    # Past six days: the world gives only daily totals; spread each day over
    # the four agents with today's agent mix, summing to the day exactly.
    agent_mix = [31, 19, 8, 5]  # main, cs, work, review (万)
    for row in world_usage["by_day"]:
        day = shifted(date.fromisoformat(str(row["date"])))
        if day == today:
            continue
        total = int(row["tokens"])
        parts = _largest_remainder(total, agent_mix)
        for j, (agent_id, tokens) in enumerate(
            zip(("main", "cs", "work", "review"), parts, strict=True)
        ):
            await record(
                tokens=tokens,
                model="deepseek-v4.1-flash",
                agent_id=agent_id,
                at=at_on(day, 10 + j, 15 + j * 7),
            )

    actor_wan: dict[str, int] = {
        str(row["agent_or_worker"]): int(row["wan"]) for row in world_usage["today_by_agent"]
    }
    thing_rows = world_usage["today_by_thing"]
    thing_wan = {str(row["session_id"]): int(row["wan"]) for row in thing_rows}
    thing_id_of = {
        str(row["session_id"]): (str(row["thing_id"]) if row.get("thing_id") else "")
        for row in thing_rows
    }

    # cc (Claude Code): the three named sessions share the cc actor total,
    # weighted by the world's thing figures.
    cc_sessions = ["wrewrite", "wnoeta", "w502"]
    cc_total = actor_wan["cc"] * 10_000
    cc_parts = _largest_remainder(cc_total, [thing_wan[s] for s in cc_sessions])
    for j, session_id in enumerate(cc_sessions):
        await record(
            tokens=cc_parts[j],
            model="claude-opus-5-5",
            worker="claude_code",
            session_id=seed.ids.get(session_id, ""),
            thing_id=seed.ids.get(thing_id_of[session_id], ""),
            at=at_on(today, 13 + j // 2, 10 + j * 12),
        )

    # codex: the world label "Codex 默认" maps to the real model key.
    await record(
        tokens=actor_wan["codex"] * 10_000,
        model="codex-default",
        worker="codex",
        session_id=seed.ids.get("r502", ""),
        thing_id=seed.ids.get("t502", ""),
        at=at_on(today, 11, 20),
    )

    # Agents: the two thing rows that are agent conversations keep their
    # full world figures; the rest of each actor's total is unattributed.
    named_agent_sessions = {"main": ("main", 9), "work": ("work-duty", 6)}
    named_tokens: dict[str, int] = {}
    for agent_id, (session_id, wan) in named_agent_sessions.items():
        tokens = wan * 10_000
        named_tokens[agent_id] = tokens
        await record(
            tokens=tokens,
            model="deepseek-v4.1-flash",
            agent_id=agent_id,
            session_id=seed.ids.get(session_id, ""),
            at=at_on(today, 9 if agent_id == "main" else 10, 5),
        )
    for j, agent_id in enumerate(("main", "cs", "work", "review")):
        rest = actor_wan[agent_id] * 10_000 - named_tokens.get(agent_id, 0)
        if rest > 0:
            await record(
                tokens=rest,
                model="deepseek-v4.1-flash",
                agent_id=agent_id,
                at=at_on(today, 11 + j, 30),
            )


async def seed_news(seed: Seed) -> None:
    """Fill the news card from the world's headlines without fetching feeds.

    The card reads its per-plugin ``feeds.json`` cache; a fresh ``checked_at``
    keeps it offline for the demo.
    """
    items = [str(x) for x in seed.world.get("overview", {}).get("news_items") or [] if x]
    if not items:
        return
    source = "demo://worth-reading"
    import time as _time

    payload = {
        "feeds": {
            source: {
                "title": "值得你看",
                "checked_at": _time.time(),
                "error": "",
                "items": [
                    {"title": title, "link": "", "published": _time.time() - i * 3600}
                    for i, title in enumerate(items)
                ],
            }
        }
    }
    data_dir = seed.container.plugins.plugin_data_dir("news")
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "feeds.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    await seed.container.plugins.update_settings("news", {"sources": [source], "limit": 5})


async def seed(seed: Seed) -> None:
    """Seed plugins, schedules, market, and usage (parts 1-4)."""
    await seed_plugins(seed)
    await seed_schedules(seed)
    await seed_market(seed)
    await seed_usage(seed)
    await seed_news(seed)
