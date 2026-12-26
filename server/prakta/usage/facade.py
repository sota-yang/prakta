"""The ``usage`` block: token recording and daily rollups."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from noeta.core.types import Usage as NoetaUsage
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

import prakta_sdk
from prakta import Facade
from prakta.db import Database

TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
#: ``tokens`` everywhere below is the sum of the four token fields.
TOKENS_SQL = (
    "(sum(input_tokens) + sum(output_tokens) + sum(cache_read_tokens) "
    "+ sum(cache_write_tokens))::bigint"
)


@dataclass(frozen=True, slots=True)
class DayTokens:
    day: date
    tokens: int


@dataclass(frozen=True, slots=True)
class ActorTokens:
    """Who spent the tokens: ``kind`` is ``worker`` (a worker name) when the
    record names one, else ``agent`` (an agent id), else ``system``."""

    kind: str
    id: str
    tokens: int


@dataclass(frozen=True, slots=True)
class ModelTokens:
    model: str
    tokens: int
    agents: tuple[str, ...] = ()
    workers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ThingTokens:
    session_id: str
    thing_id: str
    tokens: int


@dataclass(frozen=True, slots=True)
class SessionTokens:
    """What a session's model calls, or one of them, read and wrote:
    ``input`` with the part of it that came from the cache (``cached``)."""

    input: int = 0
    cached: int = 0
    output: int = 0

    def __add__(self, other: SessionTokens) -> SessionTokens:
        return SessionTokens(
            self.input + other.input, self.cached + other.cached, self.output + other.output
        )

    def as_dict(self) -> dict[str, int]:
        return {"input": self.input, "cached": self.cached, "output": self.output}


@dataclass(frozen=True, slots=True)
class UsageReport:
    """The ``/api/usage`` numbers by id; the api block adds names and labels."""

    day: date
    by_day: tuple[DayTokens, ...]
    today_by_actor: tuple[ActorTokens, ...]
    today_by_model: tuple[ModelTokens, ...]
    today_by_thing: tuple[ThingTokens, ...]
    today_rest_tokens: int
    range_total_tokens: int


def zone(name: str | None) -> tzinfo | None:
    """The IANA zone ``name``; ``None`` (the server's local zone) when empty.
    Raises ``ValueError`` for an unknown name."""
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone {name!r}") from exc


def local_day(at: datetime | None = None, tz: tzinfo | None = None) -> date:
    """The calendar day of ``at`` (now when omitted) in ``tz`` (the server's
    local zone when ``None``)."""
    return (at or datetime.now().astimezone()).astimezone(tz).date()


OWNER_TIMEZONE_KEY = "owner_timezone"


class Usage(Facade):
    """Records per-call token usage from noeta agents and workers.

    Raw records are the source of truth; ``usage_daily`` is a rollup kept
    current on every insert and rebuildable with :meth:`rollup_day`. A
    record with ``cumulative=True`` is a run's running total (Decision 21):
    only its growth over everything the run recorded before is stored, so
    summing records never double counts. Days are the owner's (``timezone``,
    default the server's local zone).
    """

    dependencies = (Database,)

    def __init__(self, db: Database, *, timezone: str | None = None) -> None:
        self.db = db
        #: The owner's zone: what "today" means in every figure.
        self.tz = zone(timezone)
        self.timezone_name = timezone or ""

    async def load_timezone(self) -> None:
        """Apply the owner's stored timezone setting (prakta.settings)."""
        try:
            async with self.db.transaction() as conn:
                cursor = await conn.execute(
                    "SELECT value FROM prakta.settings WHERE key = %s",
                    (OWNER_TIMEZONE_KEY,),
                )
                row = await cursor.fetchone()
        except Exception:  # noqa: BLE001 -- a missing table keeps the server zone
            return
        name = row[0] if row and isinstance(row[0], str) else ""
        self.set_timezone(name)

    def set_timezone(self, name: str) -> None:
        """Set the owner's zone in memory; ``""`` falls back to the server zone."""
        self.timezone_name = name or ""
        self.tz = zone(name or None)

    async def save_timezone(self, name: str) -> None:
        """Validate and store the owner's timezone; updates "today" at once."""
        name = (name or "").strip()
        zone(name or None)  # raises ValueError for an unknown zone
        self.set_timezone(name)
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.settings (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                (OWNER_TIMEZONE_KEY, Jsonb(name.strip())),
            )

    def local_day(self, at: datetime | None = None) -> date:
        """The owner's calendar day of ``at`` (now when omitted)."""
        return local_day(at, self.tz)

    # -- recording -------------------------------------------------------

    async def record(
        self,
        *,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        cost_usd: float = 0.0,
        agent_id: str = "",
        worker: str = "",
        session_id: str = "",
        run_id: str = "",
        thing_id: str = "",
        cumulative: bool = False,
        at: datetime | None = None,
    ) -> None:
        """Insert one usage record and add it to its day's rollup."""
        at = at or datetime.now().astimezone()
        values = [input_tokens, output_tokens, cache_read_tokens, cache_write_tokens]
        cost = float(cost_usd)
        async with self.db.transaction() as conn:
            if cumulative:
                if not (run_id or session_id):
                    raise ValueError("a cumulative record needs a run_id or session_id")
                values, cost = await self._growth(conn, model, run_id, session_id, values, cost)
                if not any(values) and not cost:
                    return
            day = self.local_day(at)
            await conn.execute(
                "INSERT INTO prakta.usage_records (at, day, agent_id, worker, model, session_id, "
                "run_id, thing_id, input_tokens, output_tokens, cache_read_tokens, "
                "cache_write_tokens, cost_usd, cumulative) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    at,
                    day,
                    agent_id,
                    worker,
                    model,
                    session_id,
                    run_id,
                    thing_id,
                    *values,
                    cost,
                    cumulative,
                ),
            )
            await conn.execute(
                "INSERT INTO prakta.usage_daily (day, agent_id, worker, model, session_id, "
                "thing_id, calls, input_tokens, output_tokens, cache_read_tokens, "
                "cache_write_tokens, cost_usd) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (day, agent_id, worker, model, session_id, thing_id) DO UPDATE SET "
                "calls = usage_daily.calls + EXCLUDED.calls, "
                "input_tokens = usage_daily.input_tokens + EXCLUDED.input_tokens, "
                "output_tokens = usage_daily.output_tokens + EXCLUDED.output_tokens, "
                "cache_read_tokens = usage_daily.cache_read_tokens + EXCLUDED.cache_read_tokens, "
                "cache_write_tokens = usage_daily.cache_write_tokens "
                "+ EXCLUDED.cache_write_tokens, "
                "cost_usd = usage_daily.cost_usd + EXCLUDED.cost_usd",
                (
                    day,
                    agent_id,
                    worker,
                    model,
                    session_id,
                    thing_id,
                    0 if cumulative else 1,
                    *values,
                    cost,
                ),
            )

    async def record_model_reply(
        self,
        *,
        agent_id: str,
        model: str,
        usage: NoetaUsage,
        session_id: str = "",
        thing_id: str = "",
        at: datetime | None = None,
    ) -> None:
        """One noeta model call (``ModelReplied.response.usage``, or the
        ``usage`` of a ``turn_done``/``continue`` record). noeta's
        ``reasoning`` is part of its ``output``."""
        await self.record(
            model=model,
            input_tokens=usage.uncached,
            output_tokens=usage.output,
            cache_read_tokens=usage.cache_read,
            cache_write_tokens=usage.cache_write,
            agent_id=agent_id,
            session_id=session_id,
            thing_id=thing_id,
            at=at,
        )

    async def record_worker_usage(
        self,
        *,
        worker: str,
        usage: prakta_sdk.Usage,
        session_id: str = "",
        run_id: str = "",
        thing_id: str = "",
        model: str = "",
        at: datetime | None = None,
    ) -> None:
        """A worker's unified ``usage`` event; ``model`` fills in when the
        event names none."""
        await self.record(
            model=usage.model or model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            worker=worker,
            session_id=session_id,
            run_id=run_id,
            thing_id=thing_id,
            cumulative=usage.cumulative,
            at=at,
        )

    async def rollup_day(self, day: date) -> None:
        """Rebuild ``usage_daily`` for ``day`` from the raw records (idempotent)."""
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.usage_daily WHERE day = %s", (day,))
            await conn.execute(
                "INSERT INTO prakta.usage_daily (day, agent_id, worker, model, session_id, "
                "thing_id, calls, input_tokens, output_tokens, cache_read_tokens, "
                "cache_write_tokens, cost_usd) "
                "SELECT day, agent_id, worker, model, session_id, thing_id, "
                "count(*) FILTER (WHERE NOT cumulative), sum(input_tokens), sum(output_tokens), "
                "sum(cache_read_tokens), sum(cache_write_tokens), sum(cost_usd) "
                "FROM prakta.usage_records WHERE day = %s "
                "GROUP BY day, agent_id, worker, model, session_id, thing_id",
                (day,),
            )

    # -- queries ---------------------------------------------------------

    def today(self) -> date:
        return self.local_day()

    async def day_tokens(self, day: date) -> int:
        rows = await self._query(
            f"SELECT coalesce({TOKENS_SQL}, 0) FROM prakta.usage_daily WHERE day = %s", (day,)
        )
        return int(rows[0][0])

    async def of_sessions(self, session_ids: Sequence[str]) -> dict[str, SessionTokens]:
        """What each session used so far; one that used nothing is left out."""
        rows = await self._query(
            "SELECT session_id, "
            "sum(input_tokens + cache_read_tokens + cache_write_tokens)::bigint, "
            "sum(cache_read_tokens)::bigint, sum(output_tokens)::bigint "
            "FROM prakta.usage_records WHERE session_id = ANY(%s) GROUP BY session_id",
            (list(session_ids),),
        )
        return {str(r[0]): SessionTokens(int(r[1]), int(r[2]), int(r[3])) for r in rows}

    async def by_day(self, start: date, end: date) -> list[DayTokens]:
        """Daily totals for every day from ``start`` to ``end`` inclusive (0 when idle)."""
        rows = await self._query(
            f"SELECT day, {TOKENS_SQL} FROM prakta.usage_daily "
            "WHERE day BETWEEN %s AND %s GROUP BY day",
            (start, end),
        )
        found = {row[0]: int(row[1]) for row in rows}
        days = (end - start).days + 1
        return [
            DayTokens(start + timedelta(n), found.get(start + timedelta(n), 0))
            for n in range(max(days, 0))
        ]

    async def by_actor(self, day: date) -> list[ActorTokens]:
        """One day's tokens per worker / agent, largest first."""
        rows = await self._query(
            "SELECT CASE WHEN worker <> '' THEN 'worker' WHEN agent_id <> '' THEN 'agent' "
            "ELSE 'system' END AS kind, "
            "CASE WHEN worker <> '' THEN worker ELSE agent_id END AS who, "
            f"{TOKENS_SQL} AS tokens FROM prakta.usage_daily WHERE day = %s "
            "GROUP BY kind, who ORDER BY tokens DESC, kind, who",
            (day,),
        )
        return [ActorTokens(row[0], row[1], int(row[2])) for row in rows]

    async def by_model(self, day: date) -> list[ModelTokens]:
        """One day's tokens per model with the agents and workers that used it."""
        rows = await self._query(
            f"SELECT model, {TOKENS_SQL} AS tokens, "
            "array_remove(array_agg(DISTINCT agent_id ORDER BY agent_id), ''), "
            "array_remove(array_agg(DISTINCT worker ORDER BY worker), '') "
            "FROM prakta.usage_daily WHERE day = %s GROUP BY model ORDER BY tokens DESC, model",
            (day,),
        )
        return [ModelTokens(row[0], int(row[1]), tuple(row[2]), tuple(row[3])) for row in rows]

    async def by_thing(self, day: date, *, limit: int | None = None) -> list[ThingTokens]:
        """One day's tokens per session (and its thing), largest first."""
        rows = await self._query(
            "SELECT session_id, max(thing_id), "
            f"{TOKENS_SQL} AS tokens FROM prakta.usage_daily "
            "WHERE day = %s AND session_id <> '' GROUP BY session_id "
            "ORDER BY tokens DESC, session_id LIMIT %s",
            (day, limit),
        )
        return [ThingTokens(row[0], row[1], int(row[2])) for row in rows]

    async def report(
        self, *, days: int = 7, day: date | None = None, things: int = 5
    ) -> UsageReport:
        """Everything ``/api/usage`` shows: ``days`` daily totals ending on
        ``day`` (default today) and that day's breakdowns."""
        day = day or self.today()
        by_day = await self.by_day(day - timedelta(days=days - 1), day)
        top = await self.by_thing(day, limit=things)
        total = await self.day_tokens(day)
        return UsageReport(
            day=day,
            by_day=tuple(by_day),
            today_by_actor=tuple(await self.by_actor(day)),
            today_by_model=tuple(await self.by_model(day)),
            today_by_thing=tuple(top),
            today_rest_tokens=total - sum(t.tokens for t in top),
            range_total_tokens=sum(d.tokens for d in by_day),
        )

    # -- internals -------------------------------------------------------

    async def _query(self, sql: str, params: Any) -> list[Any]:
        async with self.db.transaction() as conn:
            cursor = await conn.execute(cast(Any, sql), params)
            return await cursor.fetchall()

    @staticmethod
    async def _growth(
        conn: AsyncConnection[Any],
        model: str,
        run_id: str,
        session_id: str,
        totals: list[int],
        cost: float,
    ) -> tuple[list[int], float]:
        # Over every record of the run, per call or cumulative and whatever
        # model it names: a worker reporting each call and then the session's
        # total (Claude Code) has its calls counted once.
        del model
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"prakta.usage:{run_id}:{session_id}",),
        )
        cursor = await conn.execute(
            "SELECT coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0), "
            "coalesce(sum(cache_read_tokens), 0), coalesce(sum(cache_write_tokens), 0), "
            "coalesce(sum(cost_usd), 0) FROM prakta.usage_records "
            "WHERE run_id = %s AND session_id = %s",
            (run_id, session_id),
        )
        prior = await cursor.fetchone()
        assert prior is not None
        growth = [max(0, total - int(seen)) for total, seen in zip(totals, prior[:4], strict=True)]
        return growth, max(0.0, cost - float(prior[4]))
