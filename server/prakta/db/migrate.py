"""Idempotent SQL migration runner.

Migrations are ``NNNN_slug.sql`` files in :data:`MIGRATIONS_DIR`, applied in
filename order inside a single transaction per file. A
``prakta.schema_version`` table records applied versions; a transaction-scoped
advisory lock serialises concurrent Prakta processes starting together
(Decision 1). Every migration must be idempotent (the SQL uses IF NOT EXISTS
and guards), and re-running the runner on an up-to-date database is a no-op.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

from psycopg import AsyncConnection

MIGRATIONS_DIR = Path(__file__).with_name("migrations")

_VERSION_RE = re.compile(r"^(\d{4})_.+\.sql$")
_LOCK_KEY = 0x50524B54  # "PRKT", transaction-scoped advisory lock


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[tuple[int, Path]]:
    """Return ``(version, path)`` for every migration, sorted by version."""
    found: list[tuple[int, Path]] = []
    for path in sorted(directory.glob("*.sql")):
        match = _VERSION_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    return found


async def ensure_version_table(conn: AsyncConnection[Any]) -> None:
    await conn.execute("CREATE SCHEMA IF NOT EXISTS prakta")
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prakta.schema_version (
            version     INTEGER PRIMARY KEY,
            name        TEXT NOT NULL,
            applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


async def applied_versions(conn: AsyncConnection[Any]) -> set[int]:
    await ensure_version_table(conn)
    rows = await conn.execute("SELECT version FROM prakta.schema_version")
    return {row[0] for row in await rows.fetchall()}


async def migrate(conn: AsyncConnection[Any], *, directory: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply every pending migration on ``conn``.

    The caller controls the transaction (typically ``Database.transaction()``);
    the advisory lock is taken within it. Returns the versions applied by
    this call.
    """
    await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
    done = await applied_versions(conn)
    applied: list[int] = []
    for version, path in migration_files(directory):
        if version in done:
            continue
        sql = path.read_text()
        async with conn.transaction():
            # Migration SQL is trusted repo content read from a versioned file;
            # psycopg's LiteralString query type cannot model file contents.
            await conn.execute(cast(Any, sql))
            await conn.execute(
                "INSERT INTO prakta.schema_version (version, name) VALUES (%s, %s)",
                (version, path.name),
            )
        applied.append(version)
    return applied
