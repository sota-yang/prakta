"""SQL for the memories block's table."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row

Row = dict[str, Any]
Conn = AsyncConnection[Any]


async def note(
    conn: Conn, agent_id: str, files: Sequence[str], session_id: str, how: str, at: datetime
) -> None:
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT INTO prakta.memory_uses (agent_id, file, session_id, how, at)"
            " VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (agent_id, file, session_id, how)"
            " DO UPDATE SET at = greatest(prakta.memory_uses.at, excluded.at)",
            [(agent_id, file, session_id, how, at) for file in files],
        )


async def last_used(conn: Conn, agent_id: str) -> dict[str, datetime]:
    cur = await conn.execute(
        "SELECT file, max(at) FROM prakta.memory_uses"
        " WHERE agent_id = %s AND how = 'used' GROUP BY file",
        (agent_id,),
    )
    return {file: at for file, at in await cur.fetchall()}


async def of_file(conn: Conn, agent_id: str, file: str) -> list[Row]:
    """The conversations that used or wrote a memory, the latest first."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT session_id, how, at FROM prakta.memory_uses"
            " WHERE agent_id = %s AND file = %s ORDER BY at DESC, session_id",
            (agent_id, file),
        )
        return await cur.fetchall()


async def of_session(conn: Conn, session_id: str) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT agent_id, file, max(at) AS at, bool_or(how = 'used') AS used,"
            " bool_or(how = 'written') AS written FROM prakta.memory_uses"
            " WHERE session_id = %s GROUP BY agent_id, file ORDER BY max(at) DESC, file",
            (session_id,),
        )
        return await cur.fetchall()


async def forget(conn: Conn, agent_id: str, files: Sequence[str] | None = None) -> None:
    """Forget the uses of some files, or of all an agent's."""
    await conn.execute(
        "DELETE FROM prakta.memory_uses WHERE agent_id = %(agent)s"
        " AND (%(files)s::text[] IS NULL OR file = ANY(%(files)s))",
        {"agent": agent_id, "files": None if files is None else list(files)},
    )
