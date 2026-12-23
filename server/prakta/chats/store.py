"""SQL for the chats block's tables."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row

Row = dict[str, Any]
Conn = AsyncConnection[Any]


async def _rows(conn: Conn, sql: str, params: Any = None) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall()


async def note_missed(conn: Conn, row: Row) -> None:
    await conn.execute(
        "INSERT INTO prakta.chat_missed (agent_id, conversation_id, sender_id, who, question, why)"
        " VALUES (%(agent_id)s, %(conversation_id)s, %(sender_id)s, %(who)s, %(question)s, %(why)s)"
        " ON CONFLICT (conversation_id, sender_id) DO UPDATE SET why = excluded.why, at = now()",
        row,
    )


async def missed(conn: Conn, agent_id: str) -> list[Row]:
    return await _rows(
        conn, "SELECT * FROM prakta.chat_missed WHERE agent_id = %s ORDER BY at DESC", (agent_id,)
    )


async def settle(
    conn: Conn, *, missed_id: int = 0, conversation_id: str = "", sender_id: str = ""
) -> str | None:
    """Drop one, or a conversation's (one person's); the Bot it was about."""
    rows = await _rows(
        conn,
        "DELETE FROM prakta.chat_missed WHERE id = %(id)s OR (conversation_id = %(conversation)s"
        " AND (%(sender)s = '' OR sender_id = %(sender)s)) RETURNING agent_id",
        {"id": missed_id, "conversation": conversation_id, "sender": sender_id},
    )
    return str(rows[0]["agent_id"]) if rows else None


async def topics(conn: Conn, agent_id: str, day: date) -> dict[tuple[str, str], str]:
    rows = await _rows(
        conn,
        "SELECT * FROM prakta.chat_topics WHERE agent_id = %s AND day = %s",
        (agent_id, day),
    )
    return {(row["conversation_id"], row["sender_id"]): row["topic"] for row in rows}


async def set_topics(
    conn: Conn, agent_id: str, day: date, found: Sequence[tuple[str, str, str]]
) -> None:
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT INTO prakta.chat_topics (agent_id, day, conversation_id, sender_id, topic)"
            " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (agent_id, day, conversation_id, sender_id)"
            " DO UPDATE SET topic = excluded.topic",
            [(agent_id, day, *one) for one in found],
        )
        # A day's topics serve that day's page only.
        await cur.execute("DELETE FROM prakta.chat_topics WHERE day < %s", (day,))


async def forget_agent(conn: Conn, agent_id: str) -> None:
    await conn.execute("DELETE FROM prakta.chat_missed WHERE agent_id = %s", (agent_id,))
    await conn.execute("DELETE FROM prakta.chat_topics WHERE agent_id = %s", (agent_id,))
