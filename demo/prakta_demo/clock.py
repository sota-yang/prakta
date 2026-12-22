"""Seed step: the replayed history moved onto the world's timeline.

Replaying runs every wake within a minute or two of wall-clock time, so the
instance would show the whole world as having just happened. This step
rewrites the timestamps written while seeding: whatever a wake's processing
wrote lands at that wake's world time (plus how long into its processing it
was written, capped before the next wake), and the whole timeline is shifted
so the world's "now" is the moment seeding finished. Ages ("1 小时 2 分"),
today/earlier splits and orderings then read as in the world.

It is demo-only and writes the database directly: no product block offers a
way to rewrite history, nor should one.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from psycopg import sql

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


async def backdate(seed: Seed, marks: list[tuple[float, str]]) -> None:
    tz = ZoneInfo(
        str(seed.world["_meta"]["clock"].get("timezone_assumed", "Asia/Shanghai")).split()[0]
    )
    world_now_dt = datetime.fromisoformat(seed.world["_meta"]["clock"]["now"])
    world_now = world_now_dt.timestamp()
    parts = segments(marks, world_now, tz)
    if not parts:
        return
    # Move whole calendar days so the world's wall-clock times (14:xx) are
    # preserved on the real today, instead of shifting by the seed's elapsed
    # seconds which would stamp everything at seeding time (17:xx).
    world_day = world_now_dt.astimezone(tz).date()
    real_day = datetime.now(tz).date()
    shift = (real_day - world_day).days * 86400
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


async def seed(seed: Seed) -> None:
    await backdate(seed, sorted(seed.marks))
