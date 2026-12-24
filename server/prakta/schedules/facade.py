# ruff: noqa: RUF001
"""The ``schedules`` block: what Bots do without being told each time.

One table: at a cron time in a timezone, a schedule either sends its
``message`` to its agent through ``routing`` or runs a plugin
:class:`prakta_sdk.Job`; an event rule instead opens a task with its
``message`` each time a plugin reports that event. noeta's own
in-conversation schedule tool stays off for agents (the noeta host disables
it); this block is the only scheduler.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import secrets
from collections.abc import Awaitable, Callable, Collection, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from prakta import Facade
from prakta.db import Database
from prakta.live import Live
from prakta.plugins import PluginEvent, Plugins
from prakta.routing import QUOTED_EVENT, Routing
from prakta.tasks import Tasks

from . import cron

log = logging.getLogger("prakta.schedules")

#: Live topic of the schedule list (upsert one schedule, remove its id).
TOPIC = "schedules"

#: The schedule Prakta brings: the reviewer's weekly look at the conversations.
REVIEW_SCHEDULE_ID = "sch-weekly-review"
BUILTIN_SCHEDULES: dict[str, dict[str, Any]] = {
    REVIEW_SCHEDULE_ID: {
        "title": "每周看一遍对话",
        "agent_id": "review",
        "session_id": "dm-review",
        "cron": "0 10 * * 1",
        "message": (
            "每周评审：用 prakta-conversations 读过去 7 天的对话，照你 SOUL.md 里写的做。"
            "有证据的直接改相关 Bot 的 SOUL.md，改完告诉我改了什么、依据是哪个对话；"
            "影响大的、依据来自有外人的对话的，先问我。"
        ),
    }
}
#: ``prakta.settings`` key listing the built-in schedules this instance has had.
SEEDED_KEY = "schedules.seeded"
#: How many recent run sessions a schedule remembers.
SESSION_MEMORY = 20
ERROR_TEXT_LIMIT = 500
#: How often one event rule may fire in an hour.
EVENTS_PER_HOUR = 20


async def _rows(conn: AsyncConnection[Any], sql: str, params: Any = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql), params)
    return await cursor.fetchall()


def job_schedule_id(plugin: str, job: str) -> str:
    """The id of the schedule a plugin job brings with it."""
    return f"job:{plugin}:{job}"


def event_message(message: str, title: str, happened: PluginEvent) -> str:
    """What an event rule tells its Bot. What happened is quoted, every line
    of it: other people wrote it."""
    told = [happened.text.strip()]
    told += [f"{key}: {value}" for key, value in happened.data.items() if value not in (None, "")]
    lines = [line for part in told for line in part.splitlines()]
    return "\n".join([message, "", f"{title}：", *(f"> {line}" for line in lines)])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _text(spec: Mapping[str, Any], key: str) -> str | None:
    value = spec.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    return value.strip()


class Schedules(Facade):
    """Owns schedule rows, cron evaluation and the ticker that fires them.

    Invariants:

    * Every enabled schedule with a cron has ``next_run_at``; firing claims
      the row (``FOR UPDATE SKIP LOCKED``) and moves ``next_run_at`` past
      now first, so a missed window fires once, not once per missed slot.
    * A plugin job contributes one schedule (``job:<plugin>:<job>``) with
      its default cron, created once; the owner's edits to it stay. While
      the plugin is disabled the schedule is skipped.
    * An event rule fires once per occurrence, at most
      :data:`EVENTS_PER_HOUR` times an hour, each time in a task of its own.
    * A message, and any message a job sends, goes through
      :meth:`Routing.deliver_scheduled`, which records the turn cause.
    """

    dependencies = (Database, Routing, Plugins, Tasks, Live)

    def __init__(
        self,
        db: Database,
        routing: Routing,
        plugins: Plugins,
        tasks: Tasks,
        *,
        live: Live | None = None,
        clock: Callable[[], datetime] | None = None,
        tick_seconds: float = 30.0,
        timezone: str | None = None,
        default_agent: str = "main",
        job_timeout: float = 600.0,
    ) -> None:
        self.db = db
        self.routing = routing
        self.plugins = plugins
        self.tasks = tasks
        self.live = live
        self._clock = clock or (lambda: datetime.now(UTC))
        self._tick_seconds = tick_seconds
        #: Where a time without a zone is meant; the owner's once they said so.
        self.timezone = timezone or cron.local_timezone()
        self._default_agent = default_agent
        self._job_timeout = job_timeout
        self._ticker: asyncio.Task[None] | None = None
        self._inflight: set[str] = set()
        plugins.on_change(self.sync_jobs)
        plugins.on_event(self.on_event)

    async def _publish(self, conn: AsyncConnection[Any], op: str, data: Any) -> None:
        if self.live is not None:
            await self.live.publish(conn, TOPIC, op, data)

    # ------------------------------------------------------------- reading

    async def list_schedules(
        self, *, agent_id: str | None = None, plugin_name: str | None = None
    ) -> list[dict[str, Any]]:
        """Schedules (``Schedule`` plus what they do and their last run), for
        an agent's "its work" pane or a plugin's page when filtered."""
        clauses, params = [], []
        if agent_id is not None:
            clauses.append("agent_id = %s")
            params.append(agent_id)
        if plugin_name is not None:
            clauses.append("plugin_name = %s")
            params.append(plugin_name)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        async with self.db.transaction() as conn:
            rows = await _rows(
                conn, f"SELECT * FROM prakta.schedules {where} ORDER BY created_at, id", params
            )
        return [self._out(row) for row in rows]

    async def get(self, schedule_id: str) -> dict[str, Any]:
        async with self.db.transaction() as conn:
            return self._out(await self._row(conn, schedule_id))

    async def _row(self, conn: AsyncConnection[Any], schedule_id: str) -> dict[str, Any]:
        rows = await _rows(conn, "SELECT * FROM prakta.schedules WHERE id = %s", (schedule_id,))
        if not rows:
            raise KeyError(f"no schedule {schedule_id!r}")
        return rows[0]

    def _out(self, row: dict[str, Any]) -> dict[str, Any]:
        when = cron.describe(row["cron"]) if row["cron"] else ""
        active = True
        if row["kind"] == "job":
            active = self.plugins.job(row["plugin_name"], row["job_name"]) is not None
        elif row["kind"] == "event":
            event = self._event(row["event"])
            active, when = event is not None, event["title"] if event else row["event"]
        return {
            "id": row["id"],
            "title": row["title"] or row["name"],
            "when": when,
            "cron": row["cron"] or None,
            "timezone": row["timezone"],
            "agent_id": row["agent_id"],
            "kind": row["kind"],
            "message": row["message"],
            "plugin_id": row["plugin_name"] or None,
            "job": row["job_name"] or None,
            "event": row["event"] or None,
            "session_id": row["target_session_id"] or None,
            "enabled": row["enabled"],
            "active": active,
            "session_ids": list(row["session_ids"] or []),
            "last_run_at": _iso(row["last_run_at"]),
            "next_run_at": _iso(row["next_run_at"]),
            "last_status": row["last_status"] or None,
            "last_error": row["last_error"] or None,
            "last_result": row["last_result"] or None,
        }

    def _event(self, event_id: str) -> dict[str, Any] | None:
        return next((e for e in self.plugins.events() if e["id"] == event_id), None)

    # ------------------------------------------------------------- writing

    def _cron(self, spec: Mapping[str, Any]) -> str | None:
        expr = _text(spec, "cron")
        if expr:
            return cron.parse(expr).expr
        when = _text(spec, "when")
        if when:
            return cron.from_description(when)
        return None

    def _next(self, expr: str, timezone: str, enabled: bool) -> datetime | None:
        if not enabled or not expr:
            return None
        return cron.next_run(cron.parse(expr), self._clock(), timezone)

    async def create(
        self, spec: Mapping[str, Any], *, schedule_id: str | None = None
    ) -> dict[str, Any]:
        """Create a schedule from ``ScheduleCreate`` fields: ``title``,
        ``agent_id``, ``cron`` (or ``when`` text), ``timezone``, ``enabled``,
        ``session_id``, and either ``message`` or ``plugin_id`` + ``job``. With
        an ``event`` (``<plugin>.<event>``) instead of a time it is a rule.
        Raises ``ValueError`` when something is missing or wrong."""
        title = _text(spec, "title") or ""
        agent_id = _text(spec, "agent_id") or ""
        message = _text(spec, "message") or ""
        plugin = _text(spec, "plugin_id") or ""
        job = _text(spec, "job") or ""
        event = _text(spec, "event") or ""
        expr = self._cron(spec) or ""
        timezone = _text(spec, "timezone") or self.timezone
        cron.zone(timezone)
        enabled = bool(spec.get("enabled", True))
        if bool(event) == bool(expr):
            raise ValueError("a schedule needs a cron expression, a when text or an event")
        if event:
            if self._event(event) is None:
                raise ValueError(f"no active plugin reports {event!r}")
            if plugin or job or not message:
                raise ValueError("an event rule needs a message, and no plugin job")
            plugin = event.split(".", 1)[0]
        if not agent_id:
            raise ValueError("a schedule needs an agent_id")
        if not event and bool(plugin) != bool(job):
            raise ValueError("a plugin job schedule needs both plugin_id and job")
        kind = "event" if event else "job" if plugin else "message"
        if kind == "message" and not message:
            raise ValueError("a schedule needs a message to send or a plugin job to run")
        schedule_id = schedule_id or f"sch-{secrets.token_hex(4)}"
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.schedules (id, name, title, agent_id, plugin_name, job_name, "
                "cron, timezone, enabled, target_session_id, next_run_at, kind, message, event) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    schedule_id,
                    title or schedule_id,
                    title,
                    agent_id,
                    plugin,
                    job,
                    expr,
                    timezone,
                    enabled,
                    _text(spec, "session_id") or "",
                    self._next(expr, timezone, enabled),
                    kind,
                    message,
                    event,
                ),
            )
            view = self._out(await self._row(conn, schedule_id))
            await self._publish(conn, "upsert", view)
            return view

    async def update(self, schedule_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Change ``title``, ``cron``/``when``, ``timezone``, ``enabled``,
        ``agent_id``, ``message`` or ``session_id``; recomputes the next run."""
        async with self.db.transaction() as conn:
            row = await self._row(conn, schedule_id)
            title = _text(changes, "title")
            agent_id = _text(changes, "agent_id")
            message = _text(changes, "message")
            session_id = _text(changes, "session_id")
            expr = self._cron(changes) or row["cron"]
            timezone = _text(changes, "timezone") or row["timezone"]
            cron.zone(timezone)
            enabled = bool(changes["enabled"]) if "enabled" in changes else row["enabled"]
            if agent_id == "":
                raise ValueError("a schedule needs an agent_id")
            if row["kind"] != "job" and message == "":
                raise ValueError("a schedule needs a message")
            if row["kind"] == "event" and self._cron(changes):
                raise ValueError("an event rule has no time")
            await conn.execute(
                "UPDATE prakta.schedules SET title = %s, name = %s, agent_id = %s, message = %s, "
                "target_session_id = %s, cron = %s, timezone = %s, enabled = %s, "
                "next_run_at = %s WHERE id = %s",
                (
                    row["title"] if title is None else title,
                    row["name"] if not title else title,
                    agent_id or row["agent_id"],
                    row["message"] if message is None else message,
                    row["target_session_id"] if session_id is None else session_id,
                    expr,
                    timezone,
                    enabled,
                    self._next(expr, timezone, enabled),
                    schedule_id,
                ),
            )
            view = self._out(await self._row(conn, schedule_id))
            await self._publish(conn, "upsert", view)
            return view

    async def move_timezone(self, name: str) -> None:
        """The owner's zone is ``name`` now (``""``: this machine's). What ran
        by their old one follows: 09:00 stays 09:00 to them."""
        old, self.timezone = self.timezone, name or cron.local_timezone()
        if old == self.timezone:
            return
        for row in await self.list_schedules():
            if row["timezone"] == old:
                await self.update(row["id"], {"timezone": self.timezone})

    async def set_enabled(self, schedule_id: str, enabled: bool) -> dict[str, Any]:
        """Enable (next run computed from now) or disable a schedule."""
        return await self.update(schedule_id, {"enabled": enabled})

    async def delete(self, schedule_id: str) -> None:
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "DELETE FROM prakta.schedules WHERE id = %s", (schedule_id,)
            )
            if cursor.rowcount == 0:
                raise KeyError(f"no schedule {schedule_id!r}")
            await self._publish(conn, "remove", {"id": schedule_id})

    async def give_up_agent(self, agent_id: str) -> None:
        """An agent is about to be deleted: what it does on its own goes with
        it, and the plugins' jobs it did go to the main one."""
        for row in await self.list_schedules(agent_id=agent_id):
            if row["kind"] == "job":
                await self.update(row["id"], {"agent_id": self._default_agent})
            else:
                await self.delete(row["id"])

    async def seed_builtin(self, agent_ids: Collection[str]) -> list[str]:
        """Create each built-in schedule this instance never had; one whose
        agent is not among ``agent_ids`` waits for a later start. Returns the
        ids created."""
        async with self.db.transaction() as conn:
            rows = await _rows(
                conn, "SELECT value FROM prakta.settings WHERE key = %s", (SEEDED_KEY,)
            )
        seeded = list(rows[0]["value"]) if rows and isinstance(rows[0]["value"], list) else []
        created = []
        for schedule_id, spec in BUILTIN_SCHEDULES.items():
            if schedule_id in seeded or spec["agent_id"] not in agent_ids:
                continue
            async with self.db.transaction() as conn:
                exists = await _rows(
                    conn, "SELECT 1 FROM prakta.schedules WHERE id = %s", (schedule_id,)
                )
            if not exists:
                await self.create(spec, schedule_id=schedule_id)
                created.append(schedule_id)
            seeded.append(schedule_id)
            async with self.db.transaction() as conn:
                await conn.execute(
                    "INSERT INTO prakta.settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                    (SEEDED_KEY, Jsonb(seeded)),
                )
        return created

    async def sync_jobs(self) -> None:
        """Create the schedule of every active plugin job that has none, and
        drop job schedules whose plugin is no longer installed."""
        jobs = await self.plugins.jobs()
        async with self.db.transaction() as conn:
            for job in jobs:
                expr = ""
                if job.default_schedule:
                    try:
                        expr = cron.parse(job.default_schedule).expr
                    except ValueError as exc:
                        log.warning("plugin %s job %s: %s", job.plugin, job.name, exc)
                await conn.execute(
                    "INSERT INTO prakta.schedules (id, name, title, agent_id, plugin_name, "
                    "job_name, cron, timezone, enabled, next_run_at, kind) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'job') "
                    "ON CONFLICT (id) DO NOTHING",
                    (
                        job_schedule_id(job.plugin, job.name),
                        job.title,
                        job.title,
                        self._default_agent,
                        job.plugin,
                        job.name,
                        expr,
                        self.timezone,
                        bool(expr),
                        self._next(expr, self.timezone, bool(expr)),
                    ),
                )
            plugins = await _rows(
                conn,
                "SELECT DISTINCT plugin_name FROM prakta.schedules WHERE kind = 'job' "
                "AND plugin_name <> ''",
            )
        for row in plugins:
            try:
                await self.plugins.get(row["plugin_name"])
            except KeyError:
                async with self.db.transaction() as conn:
                    await conn.execute(
                        "DELETE FROM prakta.schedules WHERE kind = 'job' AND plugin_name = %s",
                        (row["plugin_name"],),
                    )

    # -------------------------------------------------------------- firing

    async def due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Enabled schedules whose ``next_run_at`` has come."""
        now = now or self._clock()
        async with self.db.transaction() as conn:
            rows = await _rows(
                conn,
                "SELECT * FROM prakta.schedules WHERE enabled AND next_run_at <= %s "
                "ORDER BY next_run_at, id",
                (now,),
            )
        return [self._out(row) for row in rows]

    async def run_due(self) -> int:
        """Fire every due schedule; returns how many fired. A plugin job
        whose plugin is disabled and what a paused agent would do are skipped
        (the next run still moves on)."""
        now = self._clock()
        claimed: list[dict[str, Any]] = []
        async with self.db.transaction() as conn:
            rows = await _rows(
                conn,
                "SELECT * FROM prakta.schedules WHERE enabled AND next_run_at <= %s "
                "ORDER BY next_run_at, id FOR UPDATE SKIP LOCKED",
                (now,),
            )
            for row in rows:
                upcoming = self._next(row["cron"], row["timezone"], True)
                skipped = ""
                if row["kind"] == "job":
                    if self.plugins.job(row["plugin_name"], row["job_name"]) is None:
                        skipped = f"skipped: plugin {row['plugin_name']} is off"
                elif self.routing.paused(row["agent_id"]):
                    skipped = "skipped: the Bot is paused"
                if skipped:
                    await conn.execute(
                        "UPDATE prakta.schedules SET next_run_at = %s, last_result = %s "
                        "WHERE id = %s",
                        (upcoming, skipped, row["id"]),
                    )
                    continue
                await conn.execute(
                    "UPDATE prakta.schedules SET next_run_at = %s, last_run_at = %s, "
                    "last_status = 'running' WHERE id = %s",
                    (upcoming, now, row["id"]),
                )
                claimed.append(row)
        await asyncio.gather(*(self._fire(row) for row in claimed))
        return len(claimed)

    async def run_now(self, schedule_id: str) -> dict[str, Any]:
        """Run one schedule at once, whatever its time; its next run stays."""
        async with self.db.transaction() as conn:
            row = await self._row(conn, schedule_id)
            if row["kind"] == "event":
                raise ValueError("an event rule runs when its event happens")
            await conn.execute(
                "UPDATE prakta.schedules SET last_run_at = %s, last_status = 'running' "
                "WHERE id = %s",
                (self._clock(), schedule_id),
            )
        await self._fire(row)
        return await self.get(schedule_id)

    async def on_event(self, happened: PluginEvent) -> None:
        """Fire every enabled rule waiting for what a plugin reported."""
        event_id = f"{happened.plugin}.{happened.event}"
        now = self._clock()
        fire: list[dict[str, Any]] = []
        async with self.db.transaction() as conn:
            rows = await _rows(
                conn,
                "SELECT * FROM prakta.schedules WHERE enabled AND event = %s ORDER BY id "
                "FOR UPDATE",
                (event_id,),
            )
            for row in rows:
                if self.routing.paused(row["agent_id"]):
                    continue
                recent = [at for at in row["fired_at"] if at > now - timedelta(hours=1)]
                if len(recent) >= EVENTS_PER_HOUR:
                    await conn.execute(
                        "UPDATE prakta.schedules SET last_status = 'error', last_error = %s "
                        "WHERE id = %s",
                        (f"skipped: fired {EVENTS_PER_HOUR} times within an hour", row["id"]),
                    )
                    continue
                await conn.execute(
                    "UPDATE prakta.schedules SET fired_at = %s, last_run_at = %s, "
                    "last_status = 'running' WHERE id = %s",
                    ([*recent, now], now, row["id"]),
                )
                fire.append(row)
        title = (self._event(event_id) or {}).get("title") or event_id
        await asyncio.gather(
            *(
                self._recorded(
                    row,
                    self._open_task(row, event_message(row["message"], title, happened), happened),
                )
                for row in fire
            )
        )

    async def _recorded(self, row: dict[str, Any], delivery: Awaitable[str]) -> None:
        try:
            await self._finish(row["id"], "ok", "", "sent", [await delivery])
        except Exception as exc:  # noqa: BLE001 -- a failed run is recorded on the rule
            log.warning("event rule %s failed: %s", row["id"], exc)
            await self._finish(row["id"], "error", f"{type(exc).__name__}: {exc}", "", [])

    async def _open_task(self, row: dict[str, Any], text: str, happened: PluginEvent) -> str:
        if row["target_session_id"]:
            return await self._deliver(row, text, note=QUOTED_EVENT)
        task = await self.tasks.open(
            text,
            agent_id=row["agent_id"],
            title=happened.text or str(row.get("title") or ""),
            rule_id=row["id"],
        )
        return str(task["id"])

    async def _deliver(
        self, row: dict[str, Any], text: str, agent_id: str = "", *, note: str = ""
    ) -> str:
        result = await self.routing.deliver_scheduled(
            schedule_id=row["id"],
            agent_id=agent_id or row["agent_id"],
            text=text,
            session_id=row["target_session_id"],
            title=str(row.get("title") or ""),
            note=note,
        )
        return str(result.get("session_id") or "")

    async def _finish(
        self, schedule_id: str, status: str, error: str, result: str, sessions: list[str]
    ) -> None:
        """Record how a run ended; two runs of one rule may end together."""
        try:
            async with self.db.transaction() as conn:
                (row,) = await _rows(
                    conn, "SELECT * FROM prakta.schedules WHERE id = %s FOR UPDATE", (schedule_id,)
                )
                known = [s for s in row["session_ids"] or [] if s not in sessions]
                merged = (known + [s for s in sessions if s])[-SESSION_MEMORY:]
                await conn.execute(
                    "UPDATE prakta.schedules SET last_status = %s, last_error = %s, "
                    "last_result = %s, session_ids = %s WHERE id = %s",
                    (status, error[:ERROR_TEXT_LIMIT], result, Jsonb(merged), schedule_id),
                )
                await self._publish(conn, "upsert", self._out(await self._row(conn, schedule_id)))
        except Exception:
            log.exception("schedule %s: failed to record final status", schedule_id)

    async def _fire(self, row: dict[str, Any]) -> None:
        if row["id"] in self._inflight:
            return
        self._inflight.add(row["id"])
        sessions: list[str] = []
        status, error, result = "ok", "", ""
        try:
            try:
                if row["kind"] == "job":
                    job = self.plugins.job(row["plugin_name"], row["job_name"])
                    if job is None:
                        raise RuntimeError(
                            f"plugin {row['plugin_name']!r} has no active job {row['job_name']!r}"
                        )

                    async def messenger(text: str, agent_id: str) -> None:
                        sessions.append(await self._deliver(row, text, agent_id))

                    ctx = dataclasses.replace(
                        self.plugins.context(row["plugin_name"]), messenger=messenger
                    )
                    await asyncio.wait_for(job.run(ctx), self._job_timeout)
                    result = f"sent {len(sessions)} message(s)" if sessions else "ran"
                else:
                    sessions.append(await self._deliver(row, row["message"]))
                    result = "sent"
            except asyncio.CancelledError:
                status, error = "interrupted", "server stopped during run"
                raise
            except Exception as exc:  # noqa: BLE001 -- a failed run is recorded on the schedule
                log.warning("schedule %s failed: %s", row["id"], exc)
                status, error, result = "error", f"{type(exc).__name__}: {exc}", ""
            finally:
                await self._finish(row["id"], status, error, result, sessions)
        finally:
            self._inflight.discard(row["id"])

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        """Register plugin jobs, fill in missing next runs and start the ticker."""
        await self.sync_jobs()
        async with self.db.transaction() as conn:
            # A process killed mid-fire leaves last_status='running' forever.
            # Converge it to a terminal state; the advanced next_run means the
            # interrupted tick is not replayed (cron cadence is the contract).
            await conn.execute(
                "UPDATE prakta.schedules SET last_status = 'interrupted',"
                " last_error = 'server restarted while the run was in progress'"
                " WHERE last_status = 'running'"
            )
            rows = await _rows(
                conn,
                "SELECT * FROM prakta.schedules WHERE enabled AND next_run_at IS NULL "
                "AND cron <> ''",
            )
            for row in rows:
                await conn.execute(
                    "UPDATE prakta.schedules SET next_run_at = %s WHERE id = %s",
                    (self._next(row["cron"], row["timezone"], True), row["id"]),
                )
        if self._ticker is None:
            self._ticker = asyncio.create_task(self._tick(), name="prakta-schedules")

    async def stop(self) -> None:
        """Stop the ticker (a run in progress is cancelled)."""
        ticker, self._ticker = self._ticker, None
        if ticker is not None:
            ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ticker

    async def _tick(self) -> None:
        while True:
            try:
                await self.run_due()
            except Exception:
                log.exception("firing due schedules failed")
            await asyncio.sleep(self._tick_seconds)
