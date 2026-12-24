"""Migration runner and db helpers against the test Postgres."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

from prakta.db import (
    LIVE_CHANNEL,
    MIGRATIONS_DIR,
    Database,
    applied_versions,
    migration_files,
    notify,
)
from prakta.db import run_migrations as migrate

DSN = os.environ["PRAKTA_TEST_DATABASE_URL"]


@pytest.fixture
async def db() -> Database:
    # The migration owns schema `prakta`; each test starts from an empty one.
    async with await psycopg.AsyncConnection.connect(DSN) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.commit()
    database = Database(DSN, min_size=1, max_size=3)
    await database.open()
    yield database
    await database.close()
    async with await psycopg.AsyncConnection.connect(DSN) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.commit()


def test_migration_files_are_ordered_and_named() -> None:
    files = migration_files()
    assert files, "no migrations found"
    versions = [version for version, _ in files]
    assert versions == sorted(versions)
    assert versions[0] == 1
    assert all(path.parent == MIGRATIONS_DIR for _, path in files)


async def test_migrate_creates_schema_version_and_is_idempotent(db: Database) -> None:
    every = [version for version, _ in migration_files()]
    first = await db.migrate()
    assert first == every
    second = await db.migrate()
    assert second == []

    async with db.connection() as conn:
        versions = await applied_versions(conn)
        assert versions == set(every)
        rows = await conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'prakta' ORDER BY table_name"
        )
        names = {r[0] for r in await rows.fetchall()}
    required = {
        "machines",
        "join_tokens",
        "projects",
        "branches",
        "workspace_titles",
        "pull_requests",
        "worker_sessions",
        "worker_events",
        "things",
        "thing_sessions",
        "turn_causes",
        "asks",
        "asks_notified",
        "ask_notifications",
        "bindings",
        "schedules",
        "model_marks",
        "usage_records",
        "usage_daily",
        "plugin_installs",
        "plugin_settings",
        "markets",
        "settings",
        "session_reads",
        "schema_version",
    }
    assert required <= names


async def test_weekly_review_target_migration_preserves_owner_choice(
    db: Database, tmp_path: Path
) -> None:
    before = tmp_path / "migrations-through-0104"
    before.mkdir()
    for version, path in migration_files():
        if version <= 104:
            (before / path.name).symlink_to(path)
    async with db.transaction() as conn:
        applied = await migrate(conn, directory=before)
    assert applied[-1] == 104

    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.schedules (id, name, cron, target_session_id) VALUES "
            "('sch-weekly-review', 'weekly', '0 10 * * 1', ''), "
            "('sch-owner-target', 'owner', '0 10 * * 1', 'dm-owner'), "
            "('sch-other', 'other', '0 10 * * 1', '')"
        )
        await conn.execute("UPDATE prakta.schedules SET message = '用 prakta-conversations 读对话'")

    applied = await db.migrate()
    assert applied[:2] == [105, 106]
    async with db.connection() as conn:
        rows = await conn.execute("SELECT id, target_session_id FROM prakta.schedules ORDER BY id")
        targets = {row[0]: row[1] for row in await rows.fetchall()}
        rows = await conn.execute("SELECT id, message FROM prakta.schedules")
        messages = {row[0]: row[1] for row in await rows.fetchall()}
    assert targets == {
        "sch-weekly-review": "dm-review",
        "sch-owner-target": "dm-owner",
        "sch-other": "",
    }
    assert messages["sch-weekly-review"] == "用技能 prakta 读对话"
    assert "prakta-conversations" in messages["sch-owner-target"]


async def test_a_task_is_in_the_list_where_it_was_last_set_to_work(
    db: Database, tmp_path: Path
) -> None:
    before = tmp_path / "migrations-through-0120"
    before.mkdir()
    for version, path in migration_files():
        if version <= 120:
            (before / path.name).symlink_to(path)
    async with db.transaction() as conn:
        await migrate(conn, directory=before)
        await conn.execute(
            "INSERT INTO prakta.routing_conversations (id, agent_id, place_kind, chat_id) VALUES"
            " ('t-again', 'main', 'task', 'a'), ('t-once', 'main', 'task', 'b')"
        )
        await conn.execute(
            "INSERT INTO prakta.tasks (id, agent_id, created_at) VALUES"
            " ('t-again', 'main', '2026-01-01Z'), ('t-once', 'main', '2026-01-02Z')"
        )
        await conn.execute(
            "INSERT INTO prakta.routing_deliveries (conversation_id, task_id, inbox_seq,"
            " cause_kind, speaker, text, mid_turn, created_at) VALUES"
            " ('t-again', 't-again', 1, 'owner', '{}', 'x', false, '2026-01-03Z'),"
            " ('t-again', 't-again', 2, 'owner', '{}', 'y', true, '2026-01-04Z')"
        )
    await db.migrate()
    async with db.connection() as conn:
        rows = await conn.execute("SELECT id, started_at::date::text FROM prakta.tasks ORDER BY id")
        assert await rows.fetchall() == [("t-again", "2026-01-03"), ("t-once", "2026-01-02")]


async def test_workspace_gone_migration_marks_only_recognizable_named_worktrees(
    db: Database, tmp_path: Path
) -> None:
    before = tmp_path / "migrations-through-0105"
    before.mkdir()
    for version, path in migration_files():
        if version <= 105:
            (before / path.name).symlink_to(path)
    async with db.transaction() as conn:
        await migrate(conn, directory=before)
        await conn.execute(
            "INSERT INTO prakta.machines (id, name, token_hash) VALUES ('m1', 'main', 'hash')"
        )
        await conn.execute(
            "INSERT INTO prakta.projects (id, machine_id, path) VALUES ('p1', 'm1', '/owner/repo')"
        )
        await conn.execute(
            "INSERT INTO prakta.branches (id, project_id, name, worktree_path) "
            "VALUES ('p1/live', 'p1', 'live', '/wt/live')"
        )
        await conn.execute(
            """
            INSERT INTO prakta.worker_sessions (id, run_id, worker, project_id, branch_id,
                                                 branch, cwd)
            VALUES
              ('dangling', 'dangling', 'w', 'p1', 'p1/deleted', 'deleted', '/wt/deleted'),
              ('old-named', 'old-named', 'w', 'p1', NULL, 'old',
               '/home/o/.prakta/worktrees/p-1234/old'),
              ('base', 'base', 'w', 'p1', NULL, 'main', '/owner/repo'),
              ('live', 'live', 'w', 'p1', NULL, 'live', '/wt/live')
            """
        )

    applied = await db.migrate()
    assert applied[0] == 106
    async with db.connection() as conn:
        rows = await conn.execute(
            "SELECT id, branch_id, workspace_gone_at IS NOT NULL "
            "FROM prakta.worker_sessions ORDER BY id"
        )
        states = {row[0]: (row[1], row[2]) for row in await rows.fetchall()}
    assert states == {
        "base": (None, False),
        "dangling": (None, True),
        "live": (None, False),
        "old-named": (None, True),
    }


async def test_session_reads_migration_sets_one_cutoff(db: Database) -> None:
    await db.migrate()
    async with db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.session_reads SET read_at = 'epoch' WHERE session_id = '*'"
        )
        await conn.execute("DELETE FROM prakta.schema_version WHERE version = 109")
    # Re-running keeps the original cutoff instead of moving it forward.
    assert await db.migrate() == [109]
    async with db.connection() as conn:
        rows = await conn.execute("SELECT session_id, read_at FROM prakta.session_reads")
        reads = {row[0]: row[1].year for row in await rows.fetchall()}
    assert reads == {"*": 1970}


async def test_transaction_commits_and_rolls_back(db: Database) -> None:
    await db.migrate()
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.settings (key, value) VALUES (%s, %s::jsonb)",
            ("a", '{"x":1}'),
        )
    async with db.connection() as conn:
        row = await conn.execute("SELECT value FROM prakta.settings WHERE key='a'")
        assert (await row.fetchone())[0] == {"x": 1}

    with pytest.raises(RuntimeError):
        async with db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.settings (key, value) VALUES (%s, %s::jsonb)",
                ("b", "{}"),
            )
            raise RuntimeError("boom")

    async with db.connection() as conn:
        row = await conn.execute("SELECT count(*) FROM prakta.settings WHERE key='b'")
        assert (await row.fetchone())[0] == 0


async def test_notify_payload_commits_with_transaction(db: Database) -> None:
    await db.migrate()
    listener = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
    await listener.execute(f"LISTEN {LIVE_CHANNEL}")
    try:
        async with db.transaction() as conn:
            await notify(conn, "ping", {"hello": "world"})

        import json

        gen = listener.notifies(timeout=5)
        notification = await anext(gen)
        assert notification.channel == LIVE_CHANNEL
        body = json.loads(notification.payload)
        assert body["topic"] == "ping"
        assert body["hello"] == "world"
    finally:
        await listener.close()


async def test_notify_rolls_back_with_transaction(db: Database) -> None:
    await db.migrate()
    listener = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
    await listener.execute(f"LISTEN {LIVE_CHANNEL}")
    try:
        with pytest.raises(RuntimeError):
            async with db.transaction() as conn:
                await notify(conn, "should-rollback", {})
                raise RuntimeError("rollback")
        # No notification should arrive; the timeout proves silence.
        with pytest.raises(StopAsyncIteration):
            await anext(listener.notifies(timeout=0.5))
    finally:
        await listener.close()
