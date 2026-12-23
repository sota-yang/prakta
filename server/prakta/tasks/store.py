"""SQL for the tasks block's table."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]
Conn = AsyncConnection[Any]

#: Seen: nothing new since the owner last looked.
_SEEN = "(state <> 'done' OR COALESCE(seen_at >= changed_at, FALSE))"
_TASKS = f"SELECT *, {_SEEN} AS seen FROM prakta.tasks"


async def _rows(conn: Conn, sql: str, params: Any = None) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall()


async def insert(conn: Conn, row: Row) -> None:
    asked_from = row.get("asked_from")
    await conn.execute(
        "INSERT INTO prakta.tasks"
        " (id, title, goal, agent_id, project_id, asked_in, asked_from, rule_id)"
        " VALUES (%(id)s, %(title)s, %(goal)s, %(agent_id)s, %(project_id)s, %(asked_in)s,"
        " %(asked_from)s, %(rule_id)s)",
        {**row, "asked_from": Jsonb(asked_from) if asked_from else None},
    )


async def get(conn: Conn, task_id: str) -> Row | None:
    rows = await _rows(conn, f"{_TASKS} WHERE id = %s", (task_id,))
    return rows[0] if rows else None


async def update(conn: Conn, task_id: str, **changes: Any) -> None:
    sets = ", ".join(f"{column} = %({column})s" for column in changes)
    await conn.execute(
        cast(Any, f"UPDATE prakta.tasks SET {sets} WHERE id = %(task_id)s"),
        {**changes, "task_id": task_id},
    )


async def set_state(
    conn: Conn, task_id: str, *, state: str, result: str, done_at: datetime | None
) -> bool:
    """Keep the derived state; False when nothing changed. A task that goes
    on comes back from the archive."""
    rows = await _rows(
        conn,
        "UPDATE prakta.tasks SET state = %(state)s, result = %(result)s, done_at = %(done_at)s,"
        " changed_at = CASE WHEN state = %(state)s THEN changed_at ELSE now() END,"
        " archived_at = CASE WHEN state = 'done' AND %(state)s <> 'done'"
        " THEN NULL ELSE archived_at END"
        " WHERE id = %(id)s AND (state, result, done_at)"
        " IS DISTINCT FROM (%(state)s, %(result)s, %(done_at)s::timestamptz) RETURNING id",
        {"id": task_id, "state": state, "result": result, "done_at": done_at},
    )
    return bool(rows)


async def rename_from(conn: Conn, task_id: str, old: str, new: str) -> bool:
    """Rename a task still called ``old``; a title given meanwhile stays."""
    rows = await _rows(
        conn,
        "UPDATE prakta.tasks SET title = %s WHERE id = %s AND title = %s RETURNING id",
        (new, task_id, old),
    )
    return bool(rows)


async def claim_report(conn: Conn, task_id: str) -> bool:
    """Take the one report a task owes; False when it was already made."""
    rows = await _rows(
        conn,
        "UPDATE prakta.tasks SET reported_at = now()"
        " WHERE id = %s AND asked_in <> '' AND reported_at IS NULL RETURNING id",
        (task_id,),
    )
    return bool(rows)


async def unfinished(conn: Conn, *, agent_id: str = "") -> list[str]:
    rows = await _rows(
        conn,
        f"{_TASKS} WHERE state <> 'done' AND (%(agent)s = '' OR agent_id = %(agent)s)",
        {"agent": agent_id},
    )
    return [str(row["id"]) for row in rows]


async def owing(conn: Conn) -> list[str]:
    """Finished tasks whose result was not reported yet."""
    rows = await _rows(
        conn,
        f"{_TASKS} WHERE state = 'done' AND asked_in <> '' AND reported_at IS NULL",
    )
    return [str(row["id"]) for row in rows]


async def find(
    conn: Conn,
    *,
    states: Sequence[str] = (),
    following: bool = False,
    archived: bool = False,
    agent_id: str = "",
    project_id: str = "",
    query: str = "",
    before: tuple[datetime, str] | None = None,
    limit: int = 50,
) -> list[Row]:
    where = ["archived_at IS NOT NULL" if archived else "archived_at IS NULL"]
    params: dict[str, Any] = {"limit": limit}
    if states:
        where.append("state = ANY(%(states)s)")
        params["states"] = list(states)
    if following:
        where.append(f"(pinned OR state <> 'done' OR NOT {_SEEN})")
    if agent_id:
        where.append("agent_id = %(agent_id)s")
        params["agent_id"] = agent_id
    if project_id:
        where.append("project_id = %(project_id)s")
        params["project_id"] = project_id
    for index, word in enumerate(query.split()):
        where.append(
            f"(title ILIKE %(word{index})s OR goal ILIKE %(word{index})s"
            f" OR result ILIKE %(word{index})s)"
        )
        escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params[f"word{index}"] = f"%{escaped}%"
    if before is not None:
        where.append("(changed_at, id) < (%(before)s, %(before_id)s)")
        params["before"], params["before_id"] = before
    return await _rows(
        conn,
        f"{_TASKS} WHERE {' AND '.join(where)} ORDER BY changed_at DESC, id DESC LIMIT %(limit)s",
        params,
    )
