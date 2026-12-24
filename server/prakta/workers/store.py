"""SQL for the workers block's own tables (``worker_sessions``, ``worker_events``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]

LIVE_STATES = ("running", "waiting")
TERMINAL_STATES = ("done", "failed", "interrupted", "cancelled")


async def insert_session(conn: AsyncConnection[Any], row: Row) -> None:
    columns = list(row)
    values = [Jsonb(v) if isinstance(v, dict | list) else v for v in row.values()]
    placeholders = ", ".join(["%s"] * len(columns))
    await conn.execute(
        cast(
            Any,
            f"INSERT INTO prakta.worker_sessions ({', '.join(columns)}) VALUES ({placeholders})",
        ),
        values,
    )


async def update_session(conn: AsyncConnection[Any], session_id: str, **changes: Any) -> Row:
    sets = []
    values: list[Any] = []
    for column, value in changes.items():
        if value == "now()":
            sets.append(f"{column} = now()")
            continue
        sets.append(f"{column} = %s")
        values.append(Jsonb(value) if isinstance(value, dict | list) else value)
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(
        cast(Any, f"UPDATE prakta.worker_sessions SET {', '.join(sets)} WHERE id = %s RETURNING *"),
        [*values, session_id],
    )
    row = await cur.fetchone()
    if row is None:
        raise KeyError(f"no worker session {session_id}")
    return row


async def get_session(conn: AsyncConnection[Any], session_id: str, *, lock: bool = False) -> Row:
    """The session; ``lock`` keeps others from changing it until the
    transaction ends."""
    query = "SELECT * FROM prakta.worker_sessions WHERE id = %s OR run_id = %s"
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(query + " FOR UPDATE" if lock else query, (session_id, session_id))
    row = await cur.fetchone()
    if row is None:
        raise KeyError(f"no worker session {session_id}")
    return row


async def list_sessions(
    conn: AsyncConnection[Any],
    *,
    project_id: str | None = None,
    states: tuple[str, ...] | None = None,
    parent_id: str | None = None,
) -> list[Row]:
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(
        """
        SELECT * FROM prakta.worker_sessions
        WHERE (%(project)s::text IS NULL OR project_id = %(project)s)
          AND (%(states)s::text[] IS NULL OR state = ANY(%(states)s))
          AND (%(parent)s::text IS NULL
               OR (parent_kind = 'conversation' AND parent_id = %(parent)s))
        ORDER BY started_at DESC
        """,
        {
            "project": project_id,
            "states": list(states) if states is not None else None,
            "parent": parent_id,
        },
    )
    return await cur.fetchall()


async def list_live_for_machine(conn: AsyncConnection[Any], machine_id: str) -> list[Row]:
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(
        """
        SELECT * FROM prakta.worker_sessions
        WHERE machine_id = %s AND state = ANY(%s)
        ORDER BY started_at DESC
        """,
        (machine_id, list(LIVE_STATES)),
    )
    return await cur.fetchall()


async def list_handback_candidates(conn: AsyncConnection[Any]) -> list[Row]:
    """Terminal conversation-started sessions whose hand-back is unconfirmed."""
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(
        """
        SELECT * FROM prakta.worker_sessions
        WHERE parent_kind = 'conversation'
          AND parent_id <> ''
          AND state = ANY(%s)
          AND handback_at IS NULL
        ORDER BY ended_at NULLS LAST, started_at
        """,
        (list(TERMINAL_STATES),),
    )
    return await cur.fetchall()


async def last_seq(conn: AsyncConnection[Any], run_id: str) -> int:
    cur = await conn.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM prakta.worker_events WHERE run_id = %s", (run_id,)
    )
    row = await cur.fetchone()
    return int(row[0]) if row else 0


async def insert_event(
    conn: AsyncConnection[Any],
    run_id: str,
    seq: int,
    kind: str,
    payload: dict[str, Any],
    speaker: dict[str, Any] | None,
    *,
    process_id: str = "",
    source_line: int = 0,
    line_seq: int = 0,
) -> datetime | None:
    """Insert one event.

    Returns the event timestamp, or ``None`` when the event is a replay of an
    already-stored ``(run, process, source line, line ordinal)`` identity.
    """
    cur = await conn.execute(
        """
        INSERT INTO prakta.worker_events
            (run_id, seq, type, payload, speaker, process_id, source_line, line_seq)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (run_id, process_id, source_line, line_seq)
            WHERE source_line > 0 AND process_id <> ''
        DO NOTHING
        RETURNING at
        """,
        (
            run_id,
            seq,
            kind,
            Jsonb(payload),
            Jsonb(speaker) if speaker else None,
            process_id,
            source_line,
            line_seq,
        ),
    )
    row = await cur.fetchone()
    return row[0] if row else None


async def events(conn: AsyncConnection[Any], run_id: str, after_seq: int = 0) -> list[Row]:
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(
        "SELECT seq, at, type, payload, speaker FROM prakta.worker_events "
        "WHERE run_id = %s AND seq > %s ORDER BY seq",
        (run_id, after_seq),
    )
    return await cur.fetchall()
