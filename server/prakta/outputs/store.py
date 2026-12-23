"""SQL for the outputs block's tables."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]
Conn = AsyncConnection[Any]

#: An output with its latest version's facts.
_LATEST = """
SELECT o.*, v.version, v.kind, v.name, v.entry, v.size, v.made_by
FROM prakta.outputs o
JOIN LATERAL (
    SELECT * FROM prakta.output_versions
    WHERE output_id = o.id ORDER BY version DESC LIMIT 1
) v ON TRUE
"""


async def _rows(conn: Conn, sql: str, params: Any = None) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall()


async def get(conn: Conn, output_id: str) -> Row | None:
    rows = await _rows(conn, f"{_LATEST} WHERE o.id = %s", (output_id,))
    return rows[0] if rows else None


async def of_sessions(conn: Conn, session_ids: Sequence[str]) -> list[Row]:
    """The outputs of some sessions, the latest changed first."""
    return await _rows(
        conn,
        f"{_LATEST} WHERE o.session_id = ANY(%s) ORDER BY o.updated_at DESC, o.id",
        (list(session_ids),),
    )


async def versions(conn: Conn, output_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.output_versions WHERE output_id = %s ORDER BY version DESC",
        (output_id,),
    )


async def versions_in(conn: Conn, session_id: str) -> list[Row]:
    """Every version of a session's outputs, oldest first, with the title."""
    return await _rows(
        conn,
        "SELECT v.*, o.title FROM prakta.output_versions v"
        " JOIN prakta.outputs o ON o.id = v.output_id"
        " WHERE o.session_id = %s ORDER BY v.created_at, v.output_id, v.version",
        (session_id,),
    )


async def insert(conn: Conn, output_id: str, session_id: str, title: str) -> None:
    await conn.execute(
        "INSERT INTO prakta.outputs (id, session_id, title) VALUES (%s, %s, %s)",
        (output_id, session_id, title),
    )


async def insert_version(conn: Conn, row: Row) -> None:
    await conn.execute(
        "INSERT INTO prakta.output_versions"
        " (output_id, version, kind, name, entry, size, made_by, made_in, from_version)"
        " VALUES (%(output_id)s, %(version)s, %(kind)s, %(name)s, %(entry)s, %(size)s,"
        " %(made_by)s, %(made_in)s, %(from_version)s)",
        {**row, "made_by": Jsonb(row["made_by"])},
    )
    await conn.execute(
        "UPDATE prakta.outputs SET updated_at = now() WHERE id = %s", (row["output_id"],)
    )


async def set_title(conn: Conn, output_id: str, title: str) -> None:
    await conn.execute("UPDATE prakta.outputs SET title = %s WHERE id = %s", (title, output_id))


async def delete(conn: Conn, output_id: str) -> None:
    await conn.execute("DELETE FROM prakta.outputs WHERE id = %s", (output_id,))
