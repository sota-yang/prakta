"""SQL for the setup block's tables."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]
Conn = AsyncConnection[Any]


async def _rows(conn: Conn, sql: str, params: Any = None) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall() if cur.description else []


async def _row(conn: Conn, sql: str, params: Any = None) -> Row | None:
    rows = await _rows(conn, sql, params)
    return rows[0] if rows else None


async def add_thread(conn: Conn, kind: str, subject_id: str, conversation_id: str) -> None:
    await conn.execute(
        "INSERT INTO prakta.setup_threads (kind, subject_id, conversation_id)"
        " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (kind, subject_id, conversation_id),
    )


async def thread(conn: Conn, kind: str, subject_id: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.setup_threads WHERE kind = %s AND subject_id = %s",
        (kind, subject_id),
    )


async def thread_of(conn: Conn, conversation_id: str) -> Row | None:
    return await _row(
        conn, "SELECT * FROM prakta.setup_threads WHERE conversation_id = %s", (conversation_id,)
    )


async def threads(conn: Conn) -> list[Row]:
    return await _rows(conn, "SELECT * FROM prakta.setup_threads")


async def set_thread(conn: Conn, conversation_id: str, **values: Any) -> None:
    sets = ", ".join(f"{column} = %({column})s" for column in values)
    if "state" in values:
        values["state"] = Jsonb(values["state"])
    await conn.execute(
        cast(Any, f"UPDATE prakta.setup_threads SET {sets} WHERE conversation_id = %(id)s"),
        {**values, "id": conversation_id},
    )


_CHANGE = (
    "SELECT c.*, t.kind, t.subject_id FROM prakta.setup_changes c"
    " JOIN prakta.setup_threads t USING (conversation_id)"
)


async def add_change(conn: Conn, row: Mapping[str, Any]) -> None:
    await conn.execute(
        "INSERT INTO prakta.setup_changes (id, conversation_id, fields) VALUES (%s, %s, %s)",
        (row["id"], row["conversation_id"], Jsonb(row["fields"])),
    )


async def changes(conn: Conn, conversation_id: str) -> list[Row]:
    return await _rows(
        conn, f"{_CHANGE} WHERE c.conversation_id = %s ORDER BY c.at DESC", (conversation_id,)
    )


async def change(conn: Conn, change_id: str) -> Row | None:
    return await _row(conn, f"{_CHANGE} WHERE c.id = %s", (change_id,))


async def mark_undone(conn: Conn, change_id: str, fields: list[Row]) -> None:
    await conn.execute(
        "UPDATE prakta.setup_changes SET undone_at = now(), fields = %s WHERE id = %s",
        (Jsonb(fields), change_id),
    )
