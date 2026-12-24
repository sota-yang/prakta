"""SQL for the routing block's tables (bindings and 0040's routing_*)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Row = dict[str, Any]

MATCH_TYPES = ("owner_dm", "group", "allowlist_dms", "owner_slash_ai", "web")
_API_WAKE = {"at": "mention", "all": "every_message"}
_DB_WAKE = {"at": "at", "all": "all", "mention": "at", "every_message": "all"}


#: What ``LIKE`` would read as a pattern.
_LIKE = re.compile(r"[%_\\]")


async def _rows(
    conn: AsyncConnection[Any], sql: str, params: Sequence[Any] | Mapping[str, Any] = ()
) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(cast(Any, sql), params)
        return await cur.fetchall() if cur.description else []


async def _row(conn: AsyncConnection[Any], sql: str, params: Sequence[Any] = ()) -> Row | None:
    rows = await _rows(conn, sql, params)
    return rows[0] if rows else None


# -- bindings ------------------------------------------------------------


def db_wake_mode(value: str | None, *, match_type: str) -> str:
    """Normalize an API or DB wake mode; groups default to ``at``, the rest
    (DMs) to ``all``."""
    if value is None or value == "":
        return "at" if match_type == "group" else "all"
    if value not in _DB_WAKE:
        raise ValueError(f"unknown wake mode {value!r}")
    return _DB_WAKE[value]


def binding_view(row: Row, session_ids: Sequence[str] = ()) -> Row:
    """A binding in the API's ``Binding`` shape plus routing's own fields."""
    match_type = row["match_type"]
    group = match_type == "group"
    allowlist = list(row["allowlist"] or [])
    return {
        "id": row["id"],
        "channel": row["channel"],
        "match": row["match_label"] or row["chat_title"] or row["chat_id"] or match_type,
        "match_type": match_type,
        "agent_id": row["agent_id"],
        "wake_mode": _API_WAKE[row["wake_mode"]] if group else None,
        "session_ids": list(session_ids),
        "allowlist_size": len(allowlist) if match_type == "allowlist_dms" else None,
        "enabled": row["enabled"],
        "chat_id": row["chat_id"],
        "chat_title": row["chat_title"],
        "chat_kind": "group" if group else "dm",
        "group_note": row["group_note"],
        "note_version": row["note_version"],
        "allowlist": allowlist,
    }


async def list_bindings(
    conn: AsyncConnection[Any], *, channel: str | None = None, agent_id: str | None = None
) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.bindings WHERE (%(channel)s::text IS NULL OR channel = %(channel)s)"
        " AND (%(agent)s::text IS NULL OR agent_id = %(agent)s) ORDER BY channel, created_at, id",
        cast(Any, {"channel": channel, "agent": agent_id}),
    )


async def get_binding(conn: AsyncConnection[Any], binding_id: str) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.bindings WHERE id = %s", (binding_id,))


async def binding_sessions(
    conn: AsyncConnection[Any], binding_ids: Sequence[str]
) -> dict[str, list[str]]:
    rows = await _rows(
        conn,
        "SELECT binding_id, id FROM prakta.routing_conversations WHERE binding_id = ANY(%s)"
        " ORDER BY created_at, id",
        (list(binding_ids),),
    )
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(row["binding_id"], []).append(row["id"])
    return out


async def insert_binding(conn: AsyncConnection[Any], row: Row) -> Row:
    created = await _row(
        conn,
        "INSERT INTO prakta.bindings (id, channel, chat_id, chat_title, match_type, match_label,"
        " agent_id, wake_mode, group_note, note_version, allowlist, enabled)"
        " VALUES (%(id)s, %(channel)s, %(chat_id)s, %(chat_title)s, %(match_type)s,"
        " %(match_label)s, %(agent_id)s, %(wake_mode)s, %(group_note)s, %(note_version)s,"
        " %(allowlist)s, %(enabled)s) RETURNING *",
        cast(Any, {**row, "allowlist": Jsonb(row["allowlist"])}),
    )
    assert created is not None
    return created


async def update_binding(conn: AsyncConnection[Any], binding_id: str, changes: Row) -> Row:
    sets = ", ".join(f"{column} = %({column})s" for column in changes)
    params = {key: Jsonb(value) if key == "allowlist" else value for key, value in changes.items()}
    updated = await _row(
        conn,
        f"UPDATE prakta.bindings SET {sets} WHERE id = %(binding_id)s RETURNING *",
        cast(Any, {**params, "binding_id": binding_id}),
    )
    assert updated is not None
    return updated


async def delete_binding(conn: AsyncConnection[Any], binding_id: str) -> bool:
    row = await _row(conn, "DELETE FROM prakta.bindings WHERE id = %s RETURNING id", (binding_id,))
    if row is not None:
        await conn.execute(
            "UPDATE prakta.routing_conversations SET binding_id = NULL WHERE binding_id = %s",
            (binding_id,),
        )
    return row is not None


async def chat_binding(conn: AsyncConnection[Any], channel: str, chat_id: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.bindings WHERE channel = %s AND chat_id = %s"
        " AND match_type = 'group' AND enabled",
        (channel, chat_id),
    )


async def channel_binding(conn: AsyncConnection[Any], channel: str, match_type: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.bindings WHERE channel = %s AND match_type = %s AND enabled"
        " ORDER BY created_at LIMIT 1",
        (channel, match_type),
    )


async def allowlist_binding(conn: AsyncConnection[Any], channel: str, sender_id: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.bindings WHERE channel = %s AND match_type = 'allowlist_dms'"
        " AND enabled AND allowlist ? %s ORDER BY created_at LIMIT 1",
        (channel, sender_id),
    )


# -- unbound chats -------------------------------------------------------


async def record_unbound(conn: AsyncConnection[Any], row: Row) -> None:
    await conn.execute(
        "INSERT INTO prakta.routing_unbound_chats (channel, chat_id, chat_title, chat_kind,"
        " last_sender_id, last_sender_name, last_sender_owner)"
        " VALUES (%(channel)s, %(chat_id)s, %(chat_title)s, %(chat_kind)s, %(sender_id)s,"
        " %(sender_name)s, %(is_owner)s)"
        " ON CONFLICT (channel, chat_id) DO UPDATE SET"
        "  chat_title = COALESCE(NULLIF(EXCLUDED.chat_title, ''),"
        "                        prakta.routing_unbound_chats.chat_title),"
        "  chat_kind = EXCLUDED.chat_kind, last_sender_id = EXCLUDED.last_sender_id,"
        "  last_sender_name = EXCLUDED.last_sender_name,"
        "  last_sender_owner = EXCLUDED.last_sender_owner, last_seen_at = now()",
        cast(Any, row),
    )


async def unbound_chats(conn: AsyncConnection[Any]) -> list[Row]:
    """Unbound chats seen, latest first, without those bound since (by chat
    id, or a DM whose chat or last sender is on an allowlist)."""
    return await _rows(
        conn,
        "SELECT u.* FROM prakta.routing_unbound_chats u WHERE NOT EXISTS ("
        " SELECT 1 FROM prakta.bindings b WHERE b.channel = u.channel AND ("
        "  (b.chat_id <> '' AND b.chat_id = u.chat_id) OR (b.match_type = 'allowlist_dms'"
        "   AND (b.allowlist ? u.chat_id OR b.allowlist ? u.last_sender_id))))"
        " ORDER BY u.last_seen_at DESC, u.channel, u.chat_id",
    )


async def owner_dm_chat(conn: AsyncConnection[Any], channel: str) -> str | None:
    """The chat the owner last wrote to the bot from on ``channel`` (their DM
    with it), or ``None`` when they never have."""
    row = await _row(
        conn,
        "SELECT m.chat_id FROM prakta.routing_messages m"
        " JOIN prakta.routing_conversations c ON c.id = m.conversation_id"
        " WHERE m.channel = %s AND m.is_owner AND c.place_kind = 'owner_dm'"
        " ORDER BY m.seq DESC LIMIT 1",
        (channel,),
    )
    return str(row["chat_id"]) if row else None


async def is_owner_dm_chat(conn: AsyncConnection[Any], channel: str, chat_id: str) -> bool:
    """Whether this chat supplied an owner message to the shared owner DM."""
    row = await _row(
        conn,
        "SELECT 1 AS hit FROM prakta.routing_messages m"
        " JOIN prakta.routing_conversations c ON c.id = m.conversation_id"
        " WHERE m.channel = %s AND m.chat_id = %s AND m.is_owner"
        " AND c.place_kind = 'owner_dm' LIMIT 1",
        (channel, chat_id),
    )
    return row is not None


async def known_chat_kind(conn: AsyncConnection[Any], channel: str, chat_id: str) -> str:
    """``group``/``dm`` from routing evidence, or ``''`` when never seen.

    A configured group binding is authoritative even before its first
    message. This lets ask callbacks fail closed instead of guessing that an
    unknown chat is a DM.
    """
    row = await _row(
        conn,
        "SELECT"
        " EXISTS (SELECT 1 FROM prakta.bindings b WHERE b.channel = %s"
        "         AND b.chat_id = %s AND b.match_type = 'group' AND b.enabled) AS bound_group,"
        " (SELECT c.chat_kind FROM prakta.routing_conversations c"
        "  WHERE c.channel = %s AND c.chat_id = %s ORDER BY c.created_at LIMIT 1) AS conv_kind,"
        " (SELECT u.chat_kind FROM prakta.routing_unbound_chats u"
        "  WHERE u.channel = %s AND u.chat_id = %s) AS unbound_kind,"
        " EXISTS (SELECT 1 FROM prakta.routing_messages m"
        "         JOIN prakta.routing_conversations c ON c.id = m.conversation_id"
        "         WHERE m.channel = %s AND m.chat_id = %s AND m.is_owner"
        "         AND c.place_kind = 'owner_dm') AS owner_dm",
        (channel, chat_id, channel, chat_id, channel, chat_id, channel, chat_id),
    )
    if row is None:
        return ""
    if row["bound_group"] or row["conv_kind"] == "group" or row["unbound_kind"] == "group":
        return "group"
    if row["owner_dm"] or row["conv_kind"] == "dm" or row["unbound_kind"] == "dm":
        return "dm"
    return ""


def unbound_view(row: Row) -> Row:
    return {
        "channel": row["channel"],
        "chat_id": row["chat_id"],
        "chat_title": row["chat_title"],
        "chat_kind": row["chat_kind"],
        "last_sender_id": row["last_sender_id"],
        "last_sender_name": row["last_sender_name"],
        "last_sender_is_owner": row["last_sender_owner"],
        "last_seen_at": row["last_seen_at"].isoformat(),
    }


# -- conversations -------------------------------------------------------

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


def _slug(value: str) -> str:
    return _UNSAFE.sub("_", value).strip("_") or "x"


def conversation_id(
    agent_id: str,
    place_kind: str,
    channel: str,
    chat_id: str,
    peer: str,
    *,
    topic_id: str = "",
    outsider: bool = False,
) -> str:
    """Deterministic, dot-free id (noeta continuations append ``.<n>``).

    The digest includes the topic only for topiced chats, so existing
    untopiced conversations keep their id and history.
    """
    agent = _slug(agent_id)
    if place_kind == "owner_dm":
        return f"dm-{agent}"
    if place_kind == "agent":
        # A prefix no other kind uses: an outsider pair's id can never be an
        # owner-only conversation's (agent ids may contain "-").
        return f"{'outside' if outsider else 'agent'}-{agent}-{_slug(peer)}"
    if place_kind == "job":
        return f"job-{agent}-{_slug(chat_id)}"
    if place_kind == "task":
        # chat_id is a short random hex; one agent has many tasks.
        return f"task-{agent}-{_slug(chat_id)}"
    if place_kind == "setup":
        # One per thing, whichever Bot has it. What a slug changes may collide.
        name = _slug(chat_id.replace(":", "-", 1))
        if name != chat_id.replace(":", "-", 1):
            name += f"-{hashlib.sha256(chat_id.encode()).hexdigest()[:6]}"
        return f"setup-{name}"
    identity = f"{channel}\0{chat_id}"
    if topic_id:
        identity += f"\0{topic_id}"
    digest = hashlib.sha256(identity.encode()).hexdigest()[:12]
    return f"chat-{agent}-{_slug(channel)}-{digest}"


def is_outsider(row: Row) -> bool:
    """Whether a conversation includes people other than the owner: a chat,
    or an agent-to-agent conversation carrying an outsider one's messages."""
    return row["place_kind"] == "chat" or bool(row["outsider"])


def conversation_view(row: Row) -> Row:
    """A conversation as other blocks see it (Session/Place vocabulary)."""
    chat = row["place_kind"] == "chat"
    return {
        "id": row["id"],
        "agent_id": row["agent_id"],
        "kind": {"chat": "chat", "job": "job"}.get(row["place_kind"], "dm"),
        "place": {
            "kind": "chat" if chat else "web",
            "channel": row["channel"],
            "chat_id": row["chat_id"],
            "title": row["chat_title"],
        },
        "place_kind": row["place_kind"],
        "chat_id": row["chat_id"],
        "chat_kind": row["chat_kind"],
        "topic_id": row["topic_id"],
        "peer_agent_id": row["peer_agent_id"],
        "binding_id": row["binding_id"],
        "current_task_id": row["current_task_id"],
        "model": row["model"],
        "effort": row["effort"],
        "outsider": is_outsider(row),
    }


async def ensure_conversation(
    conn: AsyncConnection[Any],
    *,
    agent_id: str,
    place_kind: str,
    channel: str = "",
    chat_id: str = "",
    chat_title: str = "",
    chat_kind: str = "dm",
    topic_id: str = "",
    peer: str = "",
    binding_id: str | None = None,
    outsider: bool = False,
) -> Row:
    conv_id = conversation_id(
        agent_id, place_kind, channel, chat_id, peer, topic_id=topic_id, outsider=outsider
    )
    # The table is unique by place as well, which ``ON CONFLICT (id)`` does not
    # cover: two that begin the same one at once go one after the other.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (conv_id,))
    row = await _row(
        conn,
        "INSERT INTO prakta.routing_conversations (id, agent_id, place_kind, channel, chat_id,"
        " topic_id, chat_title, chat_kind, peer_agent_id, binding_id, outsider)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO UPDATE SET"
        "  chat_title = COALESCE(NULLIF(EXCLUDED.chat_title, ''),"
        "                        prakta.routing_conversations.chat_title),"
        "  binding_id = COALESCE(EXCLUDED.binding_id, prakta.routing_conversations.binding_id)"
        " RETURNING *",
        (
            conv_id,
            agent_id,
            place_kind,
            channel,
            chat_id,
            topic_id,
            chat_title,
            chat_kind,
            peer,
            binding_id,
            outsider,
        ),
    )
    assert row is not None
    return row


async def get_conversation(conn: AsyncConnection[Any], conv_id: str) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.routing_conversations WHERE id = %s", (conv_id,))


async def list_conversations(
    conn: AsyncConnection[Any], *, agent_id: str | None = None
) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.routing_conversations"
        " WHERE %(agent)s::text IS NULL OR agent_id = %(agent)s ORDER BY created_at, id",
        cast(Any, {"agent": agent_id}),
    )


async def outsider_conversation_ids(conn: AsyncConnection[Any]) -> list[str]:
    rows = await _rows(
        conn,
        "SELECT id FROM prakta.routing_conversations WHERE place_kind = 'chat' OR outsider",
    )
    return [row["id"] for row in rows]


async def set_conversation(conn: AsyncConnection[Any], conv_id: str, **changes: Any) -> None:
    sets = ", ".join(f"{column} = %({column})s" for column in changes)
    await conn.execute(
        cast(Any, f"UPDATE prakta.routing_conversations SET {sets} WHERE id = %(conv_id)s"),
        {**changes, "conv_id": conv_id},
    )


# -- inbound messages ----------------------------------------------------


async def insert_message(conn: AsyncConnection[Any], row: Row) -> Row | None:
    """Store a routed message; ``None`` when (channel, chat, id) was seen."""
    return await _row(
        conn,
        "INSERT INTO prakta.routing_messages (channel, chat_id, message_id, conversation_id,"
        " sender_id, sender_name, is_owner, text, reply_to_id, quoted_text, topic_id, sent_at,"
        " status, asked) VALUES (%(channel)s, %(chat_id)s, %(message_id)s, %(conversation_id)s,"
        " %(sender_id)s, %(sender_name)s, %(is_owner)s, %(text)s, %(reply_to_id)s,"
        " %(quoted_text)s, %(topic_id)s, %(sent_at)s, %(status)s, %(asked)s)"
        " ON CONFLICT DO NOTHING RETURNING *",
        cast(Any, {"asked": False, **row}),
    )


async def chat_log(conn: AsyncConnection[Any], conv_id: str, limit: int) -> list[Row]:
    """The last messages of an outside chat and what was sent into it, the
    oldest first."""
    rows = await _rows(
        conn,
        "SELECT * FROM ("
        " SELECT received_at AS at, sender_id, sender_name AS who, text, asked, FALSE AS bot"
        " FROM prakta.routing_messages WHERE conversation_id = %(conv)s"
        " UNION ALL"
        " SELECT created_at, '', '', text, FALSE, TRUE"
        " FROM prakta.routing_sends WHERE conversation_id = %(conv)s"
        ") said ORDER BY at DESC LIMIT %(limit)s",
        {"conv": conv_id, "limit": limit},
    )
    return rows[::-1]


async def askers(
    conn: AsyncConnection[Any],
    agent_id: str,
    *,
    since: datetime | None,
    query: str,
    before: datetime | None,
    limit: int,
) -> list[Row]:
    """Who asked an agent something in its chats: one row per person and chat
    with their first question since then, the latest to write first."""
    return await _rows(
        conn,
        "SELECT * FROM ("
        " SELECT m.conversation_id, m.sender_id, c.channel, c.chat_title, c.chat_kind,"
        "  (array_agg(m.sender_name ORDER BY m.seq DESC))[1] AS who,"
        "  (array_agg(m.text ORDER BY m.seq))[1] AS question,"
        "  max(m.received_at) AS at, count(*) AS messages"
        " FROM prakta.routing_messages m"
        " JOIN prakta.routing_conversations c ON c.id = m.conversation_id"
        " WHERE c.agent_id = %(agent)s AND c.place_kind = 'chat' AND m.asked AND NOT m.is_owner"
        "  AND (%(since)s::timestamptz IS NULL OR m.received_at >= %(since)s)"
        "  AND (%(query)s = '' OR m.text ILIKE %(like)s OR m.sender_name ILIKE %(like)s"
        "       OR c.chat_title ILIKE %(like)s)"
        " GROUP BY m.conversation_id, m.sender_id, c.channel, c.chat_title, c.chat_kind"
        ") people WHERE (%(before)s::timestamptz IS NULL OR at < %(before)s)"
        " ORDER BY at DESC, conversation_id, sender_id LIMIT %(limit)s",
        {
            "agent": agent_id,
            "since": since,
            "query": query,
            "like": f"%{_LIKE.sub(lambda m: chr(92) + m.group(), query)}%",
            "before": before,
            "limit": limit,
        },
    )


async def buffered(conn: AsyncConnection[Any], conv_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.routing_messages WHERE conversation_id = %s"
        " AND status = 'buffered' ORDER BY seq",
        (conv_id,),
    )


async def delivering(conn: AsyncConnection[Any]) -> list[Row]:
    """Messages whose agent delivery had started but not committed."""
    return await _rows(
        conn,
        "SELECT * FROM prakta.routing_messages WHERE status = 'delivering' ORDER BY seq",
    )


async def find_message(
    conn: AsyncConnection[Any],
    channel: str,
    chat_id: str,
    message_id: str,
    *,
    conversation_id: str = "",
) -> Row | None:
    """Find by provider id, optionally within one conversation/topic."""
    if conversation_id:
        return await _row(
            conn,
            "SELECT * FROM prakta.routing_messages WHERE channel = %s AND chat_id = %s"
            " AND message_id = %s AND conversation_id = %s",
            (channel, chat_id, message_id, conversation_id),
        )
    return await _row(
        conn,
        "SELECT * FROM prakta.routing_messages WHERE channel = %s AND chat_id = %s"
        " AND message_id = %s",
        (channel, chat_id, message_id),
    )


async def set_message(conn: AsyncConnection[Any], seq: int, *, text: str, status: str) -> None:
    await conn.execute(
        "UPDATE prakta.routing_messages SET text = %s, status = %s WHERE seq = %s",
        (text, status, seq),
    )


async def mark_messages(
    conn: AsyncConnection[Any], seqs: Sequence[int], status: str, delivery_id: int | None
) -> None:
    if seqs:
        await conn.execute(
            "UPDATE prakta.routing_messages SET status = %s, delivery_id = %s WHERE seq = ANY(%s)",
            (status, delivery_id, list(seqs)),
        )


# -- deliveries ----------------------------------------------------------


async def insert_delivery(conn: AsyncConnection[Any], row: Row) -> int:
    created = await _row(
        conn,
        "INSERT INTO prakta.routing_deliveries (conversation_id, task_id, inbox_seq, cause_kind,"
        " ref, mid_turn, speaker, via, reply_target, hop, answer_to, text, metadata)"
        " VALUES (%(conversation_id)s, %(task_id)s, %(inbox_seq)s, %(cause_kind)s, %(ref)s,"
        " %(mid_turn)s, %(speaker)s, %(via)s, %(reply_target)s, %(hop)s, %(answer_to)s,"
        " %(text)s, %(metadata)s)"
        " ON CONFLICT (task_id, inbox_seq) DO UPDATE SET text = EXCLUDED.text RETURNING id",
        cast(
            Any,
            {
                **row,
                "speaker": Jsonb(row["speaker"]),
                "reply_target": Jsonb(row["reply_target"])
                if row["reply_target"] is not None
                else None,
                "metadata": Jsonb(row["metadata"]),
            },
        ),
    )
    assert created is not None
    return int(created["id"])


async def delivery_by_id(conn: AsyncConnection[Any], delivery_id: int) -> Row | None:
    return await _row(conn, "SELECT * FROM prakta.routing_deliveries WHERE id = %s", (delivery_id,))


async def delivery_by_ref(conn: AsyncConnection[Any], cause_kind: str, ref: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.routing_deliveries WHERE cause_kind = %s AND ref = %s"
        " ORDER BY id LIMIT 1",
        (cause_kind, ref),
    )


async def delivery_at(conn: AsyncConnection[Any], task_id: str, inbox_seq: int) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.routing_deliveries WHERE task_id = %s AND inbox_seq = %s",
        (task_id, inbox_seq),
    )


async def deliveries(conn: AsyncConnection[Any], conv_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.routing_deliveries WHERE conversation_id = %s ORDER BY id",
        (conv_id,),
    )


async def last_delivery(conn: AsyncConnection[Any], conv_id: str) -> Row | None:
    return await _row(
        conn,
        "SELECT * FROM prakta.routing_deliveries WHERE conversation_id = %s"
        " ORDER BY id DESC LIMIT 1",
        (conv_id,),
    )


async def last_asked(conn: AsyncConnection[Any], conv_id: str) -> Row | None:
    """The delivery of the last message a person or another Bot wrote there."""
    return await _row(
        conn,
        "SELECT * FROM prakta.routing_deliveries WHERE conversation_id = %s"
        " AND cause_kind IN ('owner', 'channel_message', 'agent_message')"
        " ORDER BY id DESC LIMIT 1",
        (conv_id,),
    )


# -- notes ---------------------------------------------------------------


async def add_note(conn: AsyncConnection[Any], conv_id: str, text: str) -> None:
    await conn.execute(
        "INSERT INTO prakta.routing_notes (conversation_id, text) VALUES (%s, %s)", (conv_id, text)
    )


async def notes(conn: AsyncConnection[Any], conv_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT id, text FROM prakta.routing_notes WHERE conversation_id = %s ORDER BY id",
        (conv_id,),
    )


async def drop_notes(conn: AsyncConnection[Any], ids: Sequence[int]) -> None:
    await conn.execute("DELETE FROM prakta.routing_notes WHERE id = ANY(%s)", (list(ids),))


# -- sends ---------------------------------------------------------------


async def send_done(conn: AsyncConnection[Any], source_key: str) -> bool:
    row = await _row(
        conn, "SELECT 1 AS done FROM prakta.routing_sends WHERE source_key = %s", (source_key,)
    )
    return row is not None


async def insert_send(conn: AsyncConnection[Any], row: Row) -> None:
    await conn.execute(
        "INSERT INTO prakta.routing_sends (conversation_id, channel, chat_id, topic_id,"
        " reply_to_id, mention_ids, text, origin, as_owner_account, platform_message_id,"
        " source_key) VALUES (%(conversation_id)s, %(channel)s, %(chat_id)s, %(topic_id)s,"
        " %(reply_to_id)s, %(mention_ids)s, %(text)s, %(origin)s, %(as_owner_account)s,"
        " %(platform_message_id)s, %(source_key)s) ON CONFLICT (source_key) DO NOTHING",
        cast(Any, {**row, "mention_ids": Jsonb(list(row["mention_ids"]))}),
    )


async def sent_by_us(
    conn: AsyncConnection[Any],
    channel: str,
    chat_id: str,
    platform_message_id: str,
    topic_id: str = "",
) -> bool:
    if not platform_message_id:
        return False
    row = await _row(
        conn,
        "SELECT 1 AS hit FROM prakta.routing_sends WHERE channel = %s AND chat_id = %s"
        " AND (topic_id = %s OR (%s <> '' AND topic_id = ''))"
        " AND %s = ANY(string_to_array(platform_message_id, ',')) LIMIT 1",
        (channel, chat_id, topic_id, topic_id, platform_message_id),
    )
    return row is not None


async def sent_chunk_matches(
    conn: AsyncConnection[Any], channel: str, chat_id: str, text: str, topic_id: str = ""
) -> bool:
    """Fallback for owner-account echoes of a long message split into chunks:
    every chunk is an exact slice of the stored full text. Only used for
    long enough chunks to avoid matching a coincidental short owner message."""
    if len(text) < 100:
        return False
    row = await _row(
        conn,
        """
        SELECT 1 AS hit FROM prakta.routing_sends
        WHERE channel = %s AND chat_id = %s
          AND (topic_id = %s OR (%s <> '' AND topic_id = ''))
          AND as_owner_account = TRUE
          AND created_at > now() - interval '2 hours'
          AND position(%s IN text) > 0
        LIMIT 1
        """,
        (channel, chat_id, topic_id, topic_id, text),
    )
    return row is not None


async def delivered_refs(
    conn: AsyncConnection[Any], cause_kind: str, refs: Sequence[str], conversation_id: str = ""
) -> set[str]:
    """Cause refs with a committed routing delivery (authoritative hand-back
    marker, independent of the best-effort turn_causes row), into one
    conversation when given."""
    if not refs:
        return set()
    rows = await _rows(
        conn,
        "SELECT DISTINCT ref FROM prakta.routing_deliveries"
        " WHERE cause_kind = %s AND ref = ANY(%s) AND (%s = '' OR conversation_id = %s)",
        (cause_kind, list(refs), conversation_id, conversation_id),
    )
    return {row["ref"] for row in rows}


async def sends(conn: AsyncConnection[Any], conv_id: str) -> list[Row]:
    return await _rows(
        conn,
        "SELECT * FROM prakta.routing_sends WHERE conversation_id = %s ORDER BY id",
        (conv_id,),
    )
