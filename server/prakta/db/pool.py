"""Async Postgres pool, transaction helper and pg_notify.

Writes that must be visible to the live fan-out run ``notify`` *inside* the
same transaction as the data change (Decision 5): the notification commits
atomically with the row, so a listener never sees a payload for a rolled-back
change.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from prakta import Facade

#: The pg_notify channel every Prakta live event is published on (Decision 5).
LIVE_CHANNEL = "prakta_live"

#: Advisory-lock key serialising migrations across processes.
MIGRATION_LOCK_KEY = 0x50524B54  # "PRKT"


class Database(Facade):
    """The ``db`` block facade: owns the psycopg connection pool.

    Every other block accesses Postgres only through this facade's
    :meth:`transaction`/:meth:`connection`; the db block owns migrations
    and :func:`notify` (Decision 5).
    """

    dependencies = ()

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 10) -> None:
        self._dsn = dsn
        self._pool = AsyncConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={"autocommit": False},
        )

    @property
    def dsn(self) -> str:
        return self._dsn

    async def open(self) -> None:
        await self._pool.open()

    async def close(self) -> None:
        await self._pool.close()

    async def __aenter__(self) -> Database:
        await self.open()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection[Any]]:
        """Borrow one connection from the pool."""
        async with self._pool.connection() as conn:
            yield conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection[Any]]:
        """One transaction; commits on clean exit, rolls back on error.

        Combine with :func:`notify` on the yielded connection to publish a
        live event atomically with the transaction's writes.
        """
        async with self._pool.connection() as conn:
            async with conn.transaction():
                yield conn

    async def execute(self, sql: str, params: Any = None) -> None:
        """Run one statement in a short autocommit-ish transaction."""
        async with self.transaction() as conn:
            await conn.execute(cast(Any, sql), params)

    async def migrate(self) -> list[int]:
        """Apply pending migrations; returns the applied version numbers."""
        from .migrate import migrate

        async with self.transaction() as conn:
            return await migrate(conn)


async def notify(
    conn: AsyncConnection[Any], topic: str, payload: dict[str, Any] | str = ""
) -> None:
    """Publish on :data:`LIVE_CHANNEL` within ``conn``'s current transaction.

    ``topic`` is carried inside the JSON payload (the PG channel is fixed so
    one LISTEN connection fans every topic out); a string payload is wrapped
    as ``{"topic": topic, "data": ...}``.
    """
    if isinstance(payload, str):
        body: dict[str, Any] = {"topic": topic, "data": payload}
    else:
        body = {"topic": topic, **payload}
    await conn.execute(
        "SELECT pg_notify(%s, %s)",
        (LIVE_CHANNEL, json.dumps(body, separators=(",", ":"), ensure_ascii=False)),
    )


@asynccontextmanager
async def transaction(conn: AsyncConnection[Any]) -> AsyncIterator[AsyncConnection[Any]]:
    """Transaction context for a connection the caller already borrowed."""
    async with conn.transaction():
        yield conn


async def listen(dsn: str) -> AsyncConnection[Any]:
    """Open a dedicated autocommit connection LISTENing on the live channel.

    The returned connection's ``notifies()`` async iterator yields
    :class:`psycopg.Notify`; the live block owns this long-lived connection.
    """
    conn = await AsyncConnection.connect(dsn, autocommit=True)
    await conn.execute(f"LISTEN {LIVE_CHANNEL}")
    return conn
