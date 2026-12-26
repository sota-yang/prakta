"""SQL for the things block's tables: turn_causes, thing_starts, thing_asks,
things and thing_sessions."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .values import Cause, Start

Row = dict[str, Any]
Conn = AsyncConnection[Any]


async def _rows(conn: Conn, sql: str, params: Sequence[Any] = ()) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall() if cur.description else []


async def _row(conn: Conn, sql: str, params: Sequence[Any] = ()) -> Row | None:
    rows = await _rows(conn, sql, params)
    return rows[0] if rows else None


def thing_id_for(root_id: str) -> str:
    """The thing a root opens: a cause root is its numeric id, a worker
    session root is ``w:<session id>`` and a task's is ``c:<conversation
    id>``, whose thing has the conversation's own id."""
    if not root_id:
        return ""
    if root_id.startswith("c:"):
        return root_id[2:]
    if root_id.startswith("w:"):
        return f"tw-{root_id[2:]}"
    return f"t{root_id}"


def _cause(row: Row) -> Cause:
    return Cause(
        id=row["id"],
        session_id=row["session_id"],
        task_id=row["task_id"],
        turn_seq=row["turn_seq"],
        kind=row["cause_kind"],
        ref=row["ref"],
        mid_turn=row["mid_turn"],
        text=row["text"],
        speaker=row["speaker"],
        root_id=row["root_id"],
        thing_id=row["thing_id"],
        metadata=row["metadata"] or {},
        created_at=row["created_at"],
    )


def _start(row: Row) -> Start:
    return Start(
        session_id=row["session_id"],
        session_kind=row["session_kind"],
        started_by=row["started_by"],
        ref=row["ref"],
        from_session_id=row["from_session_id"],
        task_id=row["task_id"],
        call_id=row["call_id"],
        parent_cause_id=row["parent_cause_id"],
        root_id=row["root_id"],
        thing_id=row["thing_id"],
        text=row["text"],
        metadata=row["metadata"] or {},
        created_at=row["created_at"],
    )


# -- turn causes -------------------------------------------------------------


async def insert_cause(conn: Conn, values: Row) -> Cause:
    row = await _row(
        conn,
        "INSERT INTO prakta.turn_causes (session_id, task_id, turn_seq, cause_kind, ref,"
        " mid_turn, text, speaker, root_id, thing_id, metadata)"
        " VALUES (%(session_id)s, %(task_id)s, %(turn_seq)s, %(kind)s, %(ref)s, %(mid_turn)s,"
        " %(text)s, %(speaker)s, %(root_id)s, %(thing_id)s, %(metadata)s)"
        " ON CONFLICT (task_id, turn_seq) WHERE task_id <> '' AND turn_seq > 0 DO NOTHING"
        " RETURNING *",
        cast(
            Any,
            {
                **values,
                "speaker": Jsonb(values["speaker"]) if values.get("speaker") else None,
                "metadata": Jsonb(values.get("metadata") or {}),
            },
        ),
    )
    if row is None:
        row = await _row(
            conn,
            "SELECT * FROM prakta.turn_causes WHERE task_id = %s AND turn_seq = %s",
            (values["task_id"], values["turn_seq"]),
        )
        assert row is not None
    return _cause(row)


async def set_cause_root(conn: Conn, cause_id: int, root_id: str) -> None:
    await conn.execute(
        "UPDATE prakta.turn_causes SET root_id = %s, thing_id = %s WHERE id = %s",
        (root_id, thing_id_for(root_id), cause_id),
    )


async def current_cause(conn: Conn, session_or_task: str) -> Cause | None:
    """The cause of the turn a conversation is in (or last was): its latest
    cause that did not join a running turn."""
    row = await _row(
        conn,
        "SELECT * FROM prakta.turn_causes WHERE NOT mid_turn AND (session_id = %s OR task_id = %s)"
        " ORDER BY id DESC LIMIT 1",
        (session_or_task, session_or_task),
    )
    return _cause(row) if row else None


async def session_of_task(conn: Conn, task_id: str) -> str:
    row = await _row(
        conn,
        "SELECT session_id FROM prakta.turn_causes WHERE task_id = %s ORDER BY id DESC LIMIT 1",
        (task_id,),
    )
    return row["session_id"] if row else ""


async def causes(conn: Conn, session_id: str) -> list[Cause]:
    rows = await _rows(
        conn, "SELECT * FROM prakta.turn_causes WHERE session_id = %s ORDER BY id", (session_id,)
    )
    return [_cause(row) for row in rows]


async def cause(conn: Conn, cause_id: int) -> Cause | None:
    row = await _row(conn, "SELECT * FROM prakta.turn_causes WHERE id = %s", (cause_id,))
    return _cause(row) if row else None


async def thing_causes(conn: Conn, thing_id: str) -> list[Cause]:
    rows = await _rows(
        conn,
        "SELECT * FROM prakta.turn_causes WHERE thing_id = %s AND NOT mid_turn ORDER BY id",
        (thing_id,),
    )
    return [_cause(row) for row in rows]


async def handed_back(conn: Conn, worker_session_ids: Sequence[str]) -> set[str]:
    rows = await _rows(
        conn,
        "SELECT DISTINCT ref FROM prakta.turn_causes"
        " WHERE cause_kind = 'worker_session' AND ref = ANY(%s)",
        (list(worker_session_ids),),
    )
    return {row["ref"] for row in rows}


# -- starts ------------------------------------------------------------------


async def insert_start(conn: Conn, values: Row) -> Start:
    row = await _row(
        conn,
        "INSERT INTO prakta.thing_starts (session_id, session_kind, started_by, ref,"
        " from_session_id, task_id, call_id, parent_cause_id, root_id, thing_id, text, metadata)"
        " VALUES (%(session_id)s, %(session_kind)s, %(started_by)s, %(ref)s,"
        " %(from_session_id)s, %(task_id)s, %(call_id)s, %(parent_cause_id)s, %(root_id)s,"
        " %(thing_id)s, %(text)s, %(metadata)s)"
        " ON CONFLICT (session_id, session_kind) DO NOTHING RETURNING *",
        cast(Any, {**values, "metadata": Jsonb(values.get("metadata") or {})}),
    )
    if row is None:
        found = await start(conn, values["session_id"], values["session_kind"])
        assert found is not None
        return found
    return _start(row)


async def start(conn: Conn, session_id: str, kind: str) -> Start | None:
    row = await _row(
        conn,
        "SELECT * FROM prakta.thing_starts WHERE session_id = %s AND session_kind = %s",
        (session_id, kind),
    )
    return _start(row) if row else None


async def starts_from(conn: Conn, session_id: str) -> list[Start]:
    """Sessions started from a conversation's turns, oldest first."""
    rows = await _rows(
        conn,
        "SELECT * FROM prakta.thing_starts WHERE from_session_id = %s ORDER BY created_at",
        (session_id,),
    )
    return [_start(row) for row in rows]


# -- asks --------------------------------------------------------------------


async def insert_ask(conn: Conn, values: Row) -> Row:
    row = await _row(
        conn,
        "INSERT INTO prakta.thing_asks (ask_id, session_id, session_kind, parent_cause_id,"
        " root_id, thing_id) VALUES (%(ask_id)s, %(session_id)s, %(session_kind)s,"
        " %(parent_cause_id)s, %(root_id)s, %(thing_id)s)"
        " ON CONFLICT (ask_id) DO NOTHING RETURNING *",
        cast(Any, values),
    )
    if row is None:
        row = await _row(
            conn, "SELECT * FROM prakta.thing_asks WHERE ask_id = %s", (values["ask_id"],)
        )
        assert row is not None
    return row


async def close_ask(conn: Conn, ask_id: str) -> Row | None:
    return await _row(
        conn,
        "UPDATE prakta.thing_asks SET open = FALSE, closed_at = now()"
        " WHERE ask_id = %s AND open RETURNING *",
        (ask_id,),
    )


async def open_ask_ids(conn: Conn) -> list[str]:
    rows = await _rows(conn, "SELECT ask_id FROM prakta.thing_asks WHERE open = TRUE")
    return [row["ask_id"] for row in rows]


async def asks_since(conn: Conn, session_id: str, since: datetime) -> list[Row]:
    """The open asks a conversation made from ``since`` on."""
    return await _rows(
        conn,
        "SELECT * FROM prakta.thing_asks WHERE session_id = %s AND open AND created_at >= %s",
        (session_id, since),
    )


async def told_since(conn: Conn, session_id: str, since: datetime) -> list[str]:
    """The conversations of the Bots a conversation told something from ``since`` on."""
    rows = await _rows(
        conn,
        "SELECT DISTINCT session_id FROM prakta.turn_causes"
        " WHERE cause_kind = 'agent_message' AND ref = %s AND created_at >= %s",
        (session_id, since),
    )
    return [row["session_id"] for row in rows]


async def thing_asks(conn: Conn, thing_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.thing_asks WHERE thing_id = %s ORDER BY created_at",
        (thing_id,),
    )


async def ask(conn: Conn, ask_id: str) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.thing_asks WHERE ask_id = %s", (ask_id,))


# -- things ------------------------------------------------------------------


async def ensure_thing(
    conn: Conn,
    *,
    thing_id: str,
    title: str,
    root_cause: str,
    root_session_id: str,
    root_session_kind: str,
    created_at: datetime,
) -> bool:
    """Create the thing row; True when it is new."""
    row = await _row(
        conn,
        "INSERT INTO prakta.things (id, title, status, root_cause, root_session_id,"
        " root_session_kind, created_at) VALUES (%s, %s, 'running', %s, %s, %s, %s)"
        " ON CONFLICT (id) DO NOTHING RETURNING id",
        (thing_id, title, root_cause, root_session_id, root_session_kind, created_at),
    )
    return row is not None


async def add_member(conn: Conn, thing_id: str, session_id: str, kind: str, role: str) -> None:
    await conn.execute(
        "INSERT INTO prakta.thing_sessions (thing_id, session_id, session_kind, role)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (thing_id, session_id, kind, role),
    )
    await conn.execute("UPDATE prakta.things SET updated_at = now() WHERE id = %s", (thing_id,))


async def thing(conn: Conn, thing_id: str) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.things WHERE id = %s", (thing_id,))


async def set_title(conn: Conn, thing_id: str, title: str) -> Row | None:
    return await _row(
        conn,
        "UPDATE prakta.things SET title = %s WHERE id = %s RETURNING id",
        (title, thing_id),
    )


async def rename_from(conn: Conn, thing_id: str, old: str, new: str) -> bool:
    """Rename a thing still titled ``old``; a title set meanwhile stays."""
    row = await _row(
        conn,
        "UPDATE prakta.things SET title = %s WHERE id = %s AND title = %s RETURNING id",
        (new, thing_id, old),
    )
    return row is not None


async def members(conn: Conn, thing_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.thing_sessions WHERE thing_id = %s"
        " ORDER BY (role = 'root') DESC, added_at, session_id",
        (thing_id,),
    )


async def things_of(conn: Conn, session_id: str, kind: str) -> list[str]:
    rows = await _rows(
        conn,
        "SELECT s.thing_id FROM prakta.thing_sessions s JOIN prakta.things t"
        " ON t.id = s.thing_id WHERE s.session_id = %s AND s.session_kind = %s"
        " ORDER BY t.updated_at DESC, t.id",
        (session_id, kind),
    )
    return [row["thing_id"] for row in rows]


async def list_things(
    conn: Conn,
    *,
    status: Sequence[str] | None = None,
    limit: int = 100,
) -> list[Row]:
    clauses, params = [], []
    if status is not None:
        clauses.append("status = ANY(%s)")
        params.append(list(status))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    return await _rows(
        conn,
        f"SELECT * FROM prakta.things{where} ORDER BY updated_at DESC, id LIMIT %s",
        params,
    )


async def save_derived(
    conn: Conn, thing_id: str, *, status: str, result: str, done_at: datetime | None
) -> Row | None:
    """Store the derived status/result; returns the old row when they changed."""
    old = await thing(conn, thing_id)
    if old is None:
        return None
    if old["status"] == status and old["result"] == result and old["done_at"] == done_at:
        return None
    await conn.execute(
        "UPDATE prakta.things SET status = %s, result = %s, done_at = %s WHERE id = %s",
        (status, result, done_at, thing_id),
    )
    return old
