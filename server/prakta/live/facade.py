"""The ``live`` block: the one ``/api/live`` WebSocket fan-out (Decision 5)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import psycopg
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from starlette.websockets import WebSocket

from prakta import Facade
from prakta.db import Database, listen, notify

from .socket import LiveSocket, TerminalHandler
from .subscriptions import ALL_TOPICS, RESYNC, LiveEvent, Subscription

log = logging.getLogger("prakta.live")

DATA_OPS = frozenset({"snapshot", "upsert", "append", "remove"})
#: pg_notify payloads must stay under 8000 bytes; larger ones go through
#: ``live_outbox`` and the notification carries the row id.
MAX_NOTIFY_BYTES = 7900
OUTBOX_KEEP_SECONDS = 3600
OUTBOX_PRUNE_EVERY = 300.0
QUEUE_SIZE = 1000
HEARTBEAT_SECONDS = 30.0

SnapshotProvider = Callable[[str], Awaitable[Any]]


def topic_prefix(topic: str) -> str:
    return topic.split(":", 1)[0]


class Live(Facade):
    """Fans Prakta changes out to in-process subscribers and shell sockets.

    Writers call :meth:`publish` with their own transaction's connection:
    the ``pg_notify('prakta_live', …)`` commits with the change, so nothing
    is delivered for a rolled-back write. One dedicated LISTEN connection
    feeds every subscriber. When it drops, it reconnects and every
    subscriber gets a ``resync`` event (changes may have been missed).
    Events not tied to a transaction (noeta deltas) use :meth:`fan_out`.

    Frames on the wire are ``{"topic", "op", "data"}``; notifications sent
    straight through :func:`prakta.db.notify` without ``op`` are delivered
    as ``upsert`` with the remaining fields as ``data``.
    """

    dependencies = (Database,)

    def __init__(self, db: Database, *, reconnect_delay: float = 1.0) -> None:
        self.db = db
        self.reconnect_delay = reconnect_delay
        self.terminal_handler: TerminalHandler | None = None
        self._subscriptions: set[Subscription] = set()
        self._snapshots: dict[str, SnapshotProvider] = {}
        self._task: asyncio.Task[None] | None = None
        self._conn: AsyncConnection[Any] | None = None
        self._stopping = False
        self._last_prune = 0.0

    # -- lifecycle -------------------------------------------------------

    async def start(self) -> None:
        """Open the LISTEN connection and run the fan-out task."""
        if self._task is not None:
            return
        self._stopping = False
        conn = await listen(self.db.dsn)
        await self._prune_outbox()
        self._task = asyncio.create_task(self._listen_loop(conn), name="prakta-live-listen")

    async def stop(self) -> None:
        """Cancel the fan-out, close the LISTEN connection and every subscription."""
        self._stopping = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        for subscription in list(self._subscriptions):
            subscription.close()

    def listener_pid(self) -> int | None:
        """Backend pid of the LISTEN connection (diagnostics and tests)."""
        conn = self._conn
        return None if conn is None or conn.closed else conn.info.backend_pid

    # -- publishing ------------------------------------------------------

    async def publish(self, conn: AsyncConnection[Any], topic: str, op: str, data: Any) -> None:
        """Publish ``{"topic", "op", "data"}`` inside ``conn``'s transaction.

        Delivered only after that transaction commits. ``data`` must be JSON
        serialisable; payloads over pg_notify's limit go through the outbox.
        """
        if op not in DATA_OPS:
            raise ValueError(f"live op must be one of {sorted(DATA_OPS)}, not {op!r}")
        body = {"op": op, "data": data}
        encoded = json.dumps(
            {"topic": topic, **body}, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        if len(encoded) <= MAX_NOTIFY_BYTES:
            await notify(conn, topic, body)
            return
        cursor = await conn.execute(
            "INSERT INTO prakta.live_outbox (topic, op, data) VALUES (%s, %s, %s) RETURNING id",
            (topic, op, Jsonb(data)),
        )
        row = await cursor.fetchone()
        assert row is not None
        await notify(conn, topic, {"op": op, "outbox": row[0]})

    async def publish_now(self, topic: str, op: str, data: Any) -> None:
        """:meth:`publish` in a transaction of its own."""
        async with self.db.transaction() as conn:
            await self.publish(conn, topic, op, data)

    def fan_out(self, topic: str, op: str, data: Any = None) -> None:
        """Deliver to this process's subscribers now, without Postgres."""
        event = LiveEvent(topic, op, data)
        for subscription in list(self._subscriptions):
            if subscription.matches(topic):
                subscription.offer(event)

    # -- subscribing -----------------------------------------------------

    def subscribe(self, topics: Iterable[str] = ()) -> Subscription:
        """An async iterator of :class:`LiveEvent` for ``topics``.

        A topic is exact (``session:w502``), ``"prefix:*"`` or ``"*"``.
        Close it (or use ``async with``) when done.
        """
        subscription = Subscription(topics, maxsize=QUEUE_SIZE, on_close=self._discard)
        self._subscriptions.add(subscription)
        return subscription

    def subscriber_count(self) -> int:
        return len(self._subscriptions)

    def register_snapshot(self, prefix: str, provider: SnapshotProvider) -> None:
        """Serve snapshots for topics ``prefix`` and ``prefix:<id>``.

        ``provider(topic)`` returns the ``data`` of the ``snapshot`` frame a
        socket gets when it subscribes (and again after a resync).
        """
        self._snapshots[prefix] = provider

    def register_terminal_handler(self, handler: TerminalHandler) -> None:
        """Serve ``terminal:<id>`` subscriptions and input/resize frames."""
        self.terminal_handler = handler

    async def snapshot(self, topic: str) -> tuple[bool, Any]:
        """``(True, data)`` from the topic's provider, ``(False, None)`` without one."""
        provider = self._snapshots.get(topic_prefix(topic))
        if provider is None:
            return False, None
        try:
            return True, await provider(topic)
        except Exception:
            log.exception("live: snapshot for %s failed", topic)
            return False, None

    async def websocket(self, websocket: WebSocket) -> None:
        """The ``/api/live`` endpoint. Authentication is the auth middleware's."""
        await LiveSocket(self, websocket).run()

    # -- internals -------------------------------------------------------

    def _discard(self, subscription: Subscription) -> None:
        self._subscriptions.discard(subscription)

    async def _listen_loop(self, conn: AsyncConnection[Any] | None) -> None:
        while not self._stopping:
            if conn is None:
                try:
                    conn = await listen(self.db.dsn)
                except psycopg.Error as exc:
                    log.warning("live: LISTEN reconnect failed: %s", exc)
                    await asyncio.sleep(self.reconnect_delay)
                    continue
                self.fan_out(ALL_TOPICS, RESYNC)
            self._conn = conn
            try:
                while True:
                    async for note in conn.notifies(timeout=HEARTBEAT_SECONDS):
                        await self._deliver(note.payload)
                    # A peer that vanished without closing the socket never
                    # raises from notifies(); a round trip finds out.
                    await asyncio.wait_for(conn.execute("SELECT 1"), HEARTBEAT_SECONDS)
            except (psycopg.Error, TimeoutError) as exc:
                log.warning("live: LISTEN connection lost: %s", exc)
            finally:
                self._conn = None
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(conn.close(), HEARTBEAT_SECONDS)
            conn = None
            if not self._stopping:
                await asyncio.sleep(self.reconnect_delay)

    async def _deliver(self, payload: str) -> None:
        try:
            body = json.loads(payload)
        except ValueError:
            return
        if not isinstance(body, dict) or not isinstance(body.get("topic"), str):
            return
        topic: str = body["topic"]
        if "outbox" in body:
            await self._deliver_outbox(topic, body["outbox"])
            return
        op = body.get("op")
        if isinstance(op, str):
            self.fan_out(topic, op, body.get("data"))
        else:
            self.fan_out(topic, "upsert", {k: v for k, v in body.items() if k != "topic"})

    async def _deliver_outbox(self, topic: str, outbox_id: Any) -> None:
        try:
            async with self.db.transaction() as conn:
                cursor = await conn.execute(
                    "SELECT topic, op, data FROM prakta.live_outbox WHERE id = %s", (outbox_id,)
                )
                row = await cursor.fetchone()
        except psycopg.Error as exc:
            log.warning("live: reading outbox row %s failed: %s", outbox_id, exc)
            row = None
        if row is None:
            self.fan_out(topic, RESYNC)
        else:
            self.fan_out(row[0], row[1], row[2])
        if time.monotonic() - self._last_prune > OUTBOX_PRUNE_EVERY:
            await self._prune_outbox()

    async def _prune_outbox(self) -> None:
        self._last_prune = time.monotonic()
        try:
            async with self.db.transaction() as conn:
                await conn.execute(
                    "DELETE FROM prakta.live_outbox "
                    "WHERE created_at < now() - make_interval(secs => %s)",
                    (OUTBOX_KEEP_SECONDS,),
                )
        except psycopg.Error as exc:
            log.warning("live: pruning the outbox failed: %s", exc)
