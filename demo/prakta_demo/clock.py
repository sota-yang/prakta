"""Seed step: the replayed history moved onto the world's timeline.

Replaying runs every wake within a minute or two of wall-clock time, so the
instance would show the whole world as having just happened. This step
rewrites the timestamps written while seeding: whatever a wake's processing
wrote lands at that wake's world time (plus how long into its processing it
was written, capped before the next wake), and the whole timeline is shifted
to end today (see ``moved``). Ages ("1 小时 2 分"),
today/earlier splits and orderings then read as in the world.

It is demo-only and writes the database directly: no product block offers a
way to rewrite history, nor should one.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from psycopg import AsyncConnection, sql

from prakta_demo.world import Seed

#: Timestamps the seed wrote with a meaning of their own (usage days, auth,
#: the daemon's heartbeat) stay as they are.
KEEP = {
    ("prakta", "usage_records"),
    ("prakta", "usage_daily"),
    ("prakta", "schema_version"),
    ("prakta", "auth_sessions"),
    ("prakta", "join_tokens"),
    ("prakta", "machines"),
    ("prakta", "schedules"),
}
#: noeta keeps epoch seconds in double precision columns.
NOETA_EPOCH_COLUMNS = (
    ("events", "at"),
    ("inbox", "at"),
    ("tasks", "created_at"),
    ("tasks", "updated_at"),
)


@dataclass(frozen=True)
class Segment:
    start: float  # wall clock when the wake was delivered
    world: float  # its world time, epoch seconds
    cap: float  # at most this long after ``world`` (the next wake's world time)


def world_epoch(at: str, tz: ZoneInfo) -> float | None:
    if not at:
        return None
    if "T" not in at:
        # Older days are dated only: midday of that day.
        at = f"{at}T12:00:00"
    parsed = datetime.fromisoformat(at)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.timestamp()


def segments(marks: list[tuple[float, str]], world_now: float, tz: ZoneInfo) -> list[Segment]:
    timed: list[tuple[float, float]] = []
    last = None
    for wall, at in marks:
        world = world_epoch(at, tz)
        world = last if world is None else world
        if world is None:
            continue
        timed.append((wall, world))
        last = world
    out = []
    for index, (wall, world) in enumerate(timed):
        following = timed[index + 1][1] if index + 1 < len(timed) else world_now
        out.append(Segment(wall, world, max(0.0, following - world - 1.0)))
    return out


def _case(
    column: sql.Composable, parts: list[Segment], shift: float, *, epoch: bool
) -> sql.Composed:
    """``column`` mapped segment by segment; values outside every segment
    stay as they are."""
    value: sql.Composable = column if epoch else sql.SQL("extract(epoch FROM {})").format(column)
    whens = []
    for index, part in enumerate(parts):
        end = parts[index + 1].start if index + 1 < len(parts) else time.time() + 1.0
        mapped = sql.SQL("{world} + LEAST({value} - {start}, {cap})").format(
            world=sql.Literal(part.world + shift),
            value=value,
            start=sql.Literal(part.start),
            cap=sql.Literal(part.cap),
        )
        whens.append(
            sql.SQL("WHEN {value} >= {start} AND {value} < {end} THEN {mapped}").format(
                value=value,
                start=sql.Literal(part.start),
                end=sql.Literal(end),
                mapped=mapped if epoch else sql.SQL("to_timestamp({})").format(mapped),
            )
        )
    return sql.SQL("CASE {} ELSE {} END").format(sql.SQL(" ").join(whens), column)


def _placed(at: float, parts: list[Segment], shift: float) -> float:
    """One time mapped as ``_case`` maps a column."""
    part = next((p for p in reversed(parts) if at >= p.start), None)
    return at if part is None else part.world + shift + min(at - part.start, part.cap)


async def _backdate_messages(
    conn: AsyncConnection[Any], noeta: str, parts: list[Segment], shift: float
) -> None:
    """A message keeps when it was sent inside its event."""
    events = sql.Identifier(noeta, "events")
    rows = await (
        await conn.execute(
            sql.SQL("SELECT task_id, seq, data FROM {} WHERE type = 'InputTaken'").format(events)
        )
    ).fetchall()
    for task_id, seq, data in rows:
        event = json.loads(bytes(data))
        for item in event["items"]:
            if item.get("at"):
                item["at"] = _placed(item["at"], parts, shift)
        await conn.execute(
            sql.SQL("UPDATE {} SET data = %s WHERE task_id = %s AND seq = %s").format(events),
            (json.dumps(event, ensure_ascii=False).encode(), task_id, seq),
        )


def moved(world: Mapping[str, Any]) -> tuple[datetime, float]:
    """The world's "now" on the real timeline, and how far that moves it.

    Whole calendar days, so that its wall-clock times stay on the real today;
    less where it would end in the future, which nothing said later could
    come after."""
    clock = world["_meta"]["clock"]
    tz = ZoneInfo(str(clock.get("timezone_assumed", "Asia/Shanghai")).split()[0])
    ends = datetime.fromisoformat(clock["now"])
    real = datetime.now(tz)
    days = (real.date() - ends.astimezone(tz).date()).days * 86400.0
    shift = min(days, real.timestamp() - ends.timestamp())
    return datetime.fromtimestamp(ends.timestamp() + shift, tz), shift


async def backdate(seed: Seed, marks: list[tuple[float, str]]) -> None:
    clock = seed.world["_meta"]["clock"]
    tz = ZoneInfo(str(clock.get("timezone_assumed", "Asia/Shanghai")).split()[0])
    parts = segments(marks, datetime.fromisoformat(clock["now"]).timestamp(), tz)
    if not parts:
        return
    _, shift = moved(seed.world)
    async with seed.container.db.transaction() as conn:
        columns = await (
            await conn.execute(
                "SELECT table_schema, table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'prakta' AND data_type = 'timestamp with time zone'"
            )
        ).fetchall()
        for schema, table, column in columns:
            if (schema, table) in KEEP:
                continue
            target = sql.Identifier(column)
            await conn.execute(
                sql.SQL("UPDATE {}.{} SET {} = {}").format(
                    sql.Identifier(schema),
                    sql.Identifier(table),
                    target,
                    _case(target, parts, shift, epoch=False),
                )
            )
        noeta = seed.container.noeta_host.schema
        for table, column in NOETA_EPOCH_COLUMNS:
            target = sql.Identifier(column)
            await conn.execute(
                sql.SQL("UPDATE {}.{} SET {} = {}").format(
                    sql.Identifier(noeta), sql.Identifier(table), target,
                    _case(target, parts, shift, epoch=True),
                )
            )  # fmt: skip
        await _backdate_messages(conn, noeta, parts, shift)


async def _read_by_owner(seed: Seed) -> None:
    """The owner has read everything but the main Bot's last answer. Said
    outright: the cutoff a new instance starts with is the hour it was made."""
    now, _ = moved(seed.world)
    async with seed.container.db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.session_reads SET read_at = %s WHERE session_id = '*'", (now,)
        )
    chat = await seed.container.routing.owner_dm("main")
    await seed.container.sessions.mark_read(chat["id"], read=False)


async def seed(seed: Seed) -> None:
    await backdate(seed, sorted(seed.marks))
    await _read_by_owner(seed)
