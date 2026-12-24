"""SQL for the asks block's tables (asks, asks_notified) and its setting."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]
Conn = AsyncConnection[Any]

_JSON = (
    "also_shown_in",
    "facts",
    "options",
    "extra_actions",
    "detail",
    "failure",
    "fields",
    "answered_by",
)

NOTIFY_KEY = "asks.notify"
QUIET_KEY = "asks.quiet_hours"


async def _rows(conn: Conn, sql: str, params: Sequence[Any] = ()) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall() if cur.description else []


async def _row(conn: Conn, sql: str, params: Sequence[Any] = ()) -> Row | None:
    rows = await _rows(conn, sql, params)
    return rows[0] if rows else None


def _wrap(values: Row) -> Row:
    return {k: (Jsonb(v) if k in _JSON and v is not None else v) for k, v in values.items()}


async def insert(conn: Conn, values: Row) -> Row | None:
    """Insert an ask; None when it already exists."""
    columns = list(values)
    return await _row(
        conn,
        f"INSERT INTO prakta.asks ({', '.join(columns)})"
        f" VALUES ({', '.join(f'%({c})s' for c in columns)})"
        " ON CONFLICT DO NOTHING RETURNING *",
        cast(Any, _wrap(values)),
    )


async def get(conn: Conn, ask_id: str) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.asks WHERE id = %s", (ask_id,))


async def update(conn: Conn, ask_id: str, **values: Any) -> Row | None:
    sets = ", ".join(f"{k} = %({k})s" for k in values)
    return await _row(
        conn,
        f"UPDATE prakta.asks SET {sets} WHERE id = %(id)s RETURNING *",
        cast(Any, {**_wrap(values), "id": ask_id}),
    )


async def claim(conn: Conn, ask_id: str, values: Row) -> Row | None:
    """Mark an open ask answered; None when it was not open."""
    sets = ", ".join(f"{k} = %({k})s" for k in values)
    return await _row(
        conn,
        f"UPDATE prakta.asks SET status = 'answered', answered_at = now(), {sets}"
        " WHERE id = %(id)s AND status = 'open' RETURNING *",
        cast(Any, {**_wrap(values), "id": ask_id}),
    )


async def reopen(conn: Conn, ask_id: str) -> None:
    await conn.execute(
        "UPDATE prakta.asks SET status = 'open', answer = '', picked_index = NULL,"
        " answered_at = NULL, answered_by = NULL, answered_via = '' WHERE id = %s",
        (ask_id,),
    )


async def expire(conn: Conn, ask_id: str) -> Row | None:
    return await _row(
        conn,
        "UPDATE prakta.asks SET status = 'expired' WHERE id = %s AND status = 'open' RETURNING *",
        (ask_id,),
    )


async def listing(
    conn: Conn,
    *,
    status: str | None = "open",
    session_id: str | None = None,
    thing_id: str | None = None,
    source: str | None = None,
    root_task_id: str | None = None,
    run_id: str | None = None,
    newest_first: bool = False,
) -> list[Row]:
    clauses, params = [], []
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    if session_id is not None:
        clauses.append("(session_id = %s OR also_shown_in ? %s)")
        params += [session_id, session_id]
    if thing_id is not None:
        clauses.append("thing_id = %s")
        params.append(thing_id)
    if source is not None:
        clauses.append("source = %s")
        params.append(source)
    if root_task_id is not None:
        clauses.append("root_task_id = %s")
        params.append(root_task_id)
    if run_id is not None:
        clauses.append("run_id = %s")
        params.append(run_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    order = "created_at DESC, id DESC" if newest_first else "created_at, id"
    return await _rows(conn, f"SELECT * FROM prakta.asks{where} ORDER BY {order}", params)


async def open_roots(conn: Conn) -> list[str]:
    rows = await _rows(
        conn,
        "SELECT DISTINCT root_task_id FROM prakta.asks"
        " WHERE status = 'open' AND source = 'noeta' AND root_task_id <> ''",
    )
    return [row["root_task_id"] for row in rows]


async def answered_ids(conn: Conn) -> list[str]:
    rows = await _rows(conn, "SELECT id FROM prakta.asks WHERE status <> 'open'")
    return [row["id"] for row in rows]


async def open_failure_for_session(conn: Conn, session_id: str, failure: str) -> bool:
    row = await _row(
        conn,
        """
        SELECT 1 AS hit FROM prakta.asks
        WHERE status = 'open' AND source = 'model_failure'
          AND session_id = %s
          AND failure->>'kind' = %s
        LIMIT 1
        """,
        (session_id, failure),
    )
    return row is not None


async def notified(conn: Conn, ask_ids: Sequence[str]) -> dict[str, list[str]]:
    rows = await _rows(
        conn,
        "SELECT ask_id, channel FROM prakta.asks_notified WHERE ask_id = ANY(%s)"
        " ORDER BY notified_at",
        (list(ask_ids),),
    )
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(row["ask_id"], []).append(row["channel"])
    return out


async def mark_notified(conn: Conn, ask_id: str, channel: str) -> bool:
    row = await _row(
        conn,
        "INSERT INTO prakta.asks_notified (ask_id, channel) VALUES (%s, %s)"
        " ON CONFLICT DO NOTHING RETURNING ask_id",
        (ask_id, channel),
    )
    return row is not None


async def unmark_notified(conn: Conn, ask_id: str, channel: str) -> None:
    await conn.execute(
        "DELETE FROM prakta.asks_notified WHERE ask_id = %s AND channel = %s", (ask_id, channel)
    )


async def save_notification(
    conn: Conn,
    ask_id: str,
    channel: str,
    *,
    chat_id: str,
    message_id: str,
    topic_id: str = "",
    chat_kind: str = "",
) -> None:
    """Remember the provider message after the provider accepted it."""
    await conn.execute(
        """
        INSERT INTO prakta.ask_notifications
            (ask_id, channel, chat_id, message_id, topic_id, chat_kind)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (ask_id, channel) DO UPDATE SET
            chat_id = EXCLUDED.chat_id,
            message_id = EXCLUDED.message_id,
            topic_id = EXCLUDED.topic_id,
            chat_kind = EXCLUDED.chat_kind,
            updated_at = now()
        """,
        (ask_id, channel, chat_id, message_id, topic_id, chat_kind),
    )


async def notification(conn: Conn, ask_id: str, channel: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.ask_notifications WHERE ask_id = %s AND channel = %s",
        (ask_id, channel),
    )


async def notification_for_message(
    conn: Conn, channel: str, chat_id: str, message_id: str
) -> Row | None:
    if not message_id:
        return None
    return await _row(
        conn,
        "SELECT n.* FROM prakta.ask_notifications n"
        " JOIN prakta.asks a ON a.id = n.ask_id"
        " WHERE n.channel = %s AND n.chat_id = %s AND n.message_id = %s"
        " ORDER BY n.updated_at DESC LIMIT 1",
        (channel, chat_id, message_id),
    )


async def open_notifications_for_chat(conn: Conn, channel: str, chat_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT n.* FROM prakta.ask_notifications n"
        " JOIN prakta.asks a ON a.id = n.ask_id AND a.status = 'open'"
        " WHERE n.channel = %s AND n.chat_id = %s ORDER BY a.created_at, a.id",
        (channel, chat_id),
    )


async def get_setting(conn: Conn, key: str) -> Any:
    row = await _row(conn, "SELECT value FROM prakta.settings WHERE key = %s", (key,))
    return row["value"] if row else None


async def set_setting(conn: Conn, key: str, value: Any) -> None:
    await conn.execute(
        "INSERT INTO prakta.settings (key, value) VALUES (%s, %s)"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
        (key, Jsonb(value)),
    )
