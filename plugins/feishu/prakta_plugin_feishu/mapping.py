"""Feishu ``im.message.receive_v1`` events <-> prakta_sdk messages."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from html import escape
from typing import Any

from prakta_sdk import InboundMessage

CHANNEL = "feishu"

_PLACEHOLDERS = {
    "image": "[image]",
    "audio": "[voice message]",
    "media": "[video]",
    "sticker": "[sticker]",
    "interactive": "[card]",
    "share_chat": "[shared chat]",
    "share_user": "[shared contact]",
    "merge_forward": "[forwarded messages]",
    "share_calendar_event": "[calendar event]",
    "calendar": "[calendar event]",
    "todo": "[task]",
    "vote": "[poll]",
}


def _mention_names(mentions: list[dict[str, Any]] | None) -> dict[str, str]:
    return {m["key"]: f"@{m.get('name') or 'someone'}" for m in mentions or () if m.get("key")}


def _post_text(post: dict[str, Any], names: dict[str, str]) -> str:
    if "content" not in post:  # keyed by locale: zh_cn, en_us, ...
        post = next((v for v in post.values() if isinstance(v, dict)), {})
    lines = []
    for paragraph in post.get("content") or ():
        parts = []
        for node in paragraph:
            tag = node.get("tag")
            if tag in ("text", "a", "code_block"):
                parts.append(str(node.get("text") or ""))
            elif tag == "at":
                key = str(node.get("user_id") or "")
                parts.append(names.get(key) or f"@{node.get('user_name') or key}")
            elif tag == "img":
                parts.append("[image]")
            elif tag == "media":
                parts.append("[video]")
            elif tag == "emotion":
                parts.append(f":{node.get('emoji_type', '')}:")
        lines.append("".join(parts))
    title = str(post.get("title") or "")
    return "\n".join([title, *lines] if title else lines).strip()


def content_text(message_type: str, content: str, mentions: list[dict[str, Any]] | None) -> str:
    """The text a person sees for a message body, with ``@_user_1`` keys
    replaced by the names they stand for."""
    try:
        body = json.loads(content or "{}")
    except ValueError:
        body = {}
    names = _mention_names(mentions)
    if message_type == "text":
        text = str(body.get("text") or "")
        for key, name in names.items():
            text = text.replace(key, name)
        return text
    if message_type == "post":
        return _post_text(body, names)
    if message_type == "file":
        return f"[file: {body.get('file_name') or 'unnamed'}]"
    if message_type == "location":
        return f"[location {body.get('name') or ''}]".replace(" ]", "]")
    return _PLACEHOLDERS.get(message_type, f"[{message_type}]")


def sender_ids(event: dict[str, Any]) -> dict[str, str]:
    ids = (event.get("sender") or {}).get("sender_id") or {}
    return {k: str(v) for k, v in ids.items() if v}


def reply_target(message: dict[str, Any]) -> tuple[str, str]:
    """``(reply_to_id, topic_id)``. Inside a thread (a topic) the topic is
    the root message, and answering the root itself is being in the topic,
    not a reply."""
    root, parent = str(message.get("root_id") or ""), str(message.get("parent_id") or "")
    if not message.get("thread_id"):
        return parent, ""
    return ("" if parent == root else parent), root or str(message.get("message_id") or "")


def to_inbound(
    event: dict[str, Any],
    *,
    bot_open_id: str,
    owner_id: str,
    chat_title: str = "",
    sender_name: str = "",
    quoted_text: str = "",
) -> InboundMessage | None:
    """Normalize the ``event`` part of an ``im.message.receive_v1`` payload.

    ``chat_title``, ``sender_name`` and ``quoted_text`` come from API
    lookups the caller makes.
    """
    message = event.get("message") or {}
    ids = sender_ids(event)
    sender_id = ids.get("open_id", "")
    if not message.get("message_id") or (bot_open_id and sender_id == bot_open_id):
        return None
    if message.get("message_type") == "system":
        return None
    mentions = message.get("mentions") or []
    text = content_text(
        str(message.get("message_type") or ""), str(message.get("content") or ""), mentions
    )
    if not text:
        return None
    reply_to, topic_id = reply_target(message)
    private = message.get("chat_type") == "p2p"
    created = int(message.get("create_time") or 0) / 1000
    return InboundMessage(
        channel=CHANNEL,
        chat_id=str(message.get("chat_id") or ""),
        chat_title=(sender_name or sender_id) if private else chat_title,
        chat_kind="dm" if private else "group",
        sender_id=sender_id,
        sender_name=sender_name or sender_id,
        is_owner=bool(owner_id) and owner_id in ids.values(),
        text=text,
        message_id=str(message["message_id"]),
        reply_to_id=reply_to,
        quoted_text=quoted_text if reply_to else "",
        mentions_bot=any(
            str((m.get("id") or {}).get("open_id") or "") == bot_open_id for m in mentions
        )
        and bool(bot_open_id),
        topic_id=topic_id,
        at=datetime.fromtimestamp(created, UTC).isoformat(),
        raw=event,
    )


def text_content(text: str, mentions: Sequence[tuple[str, str]] = ()) -> str:
    """A ``text`` message body: ``<at>`` tags for ``(open_id, name)`` first."""
    tags = "".join(f'<at user_id="{escape(oid)}">{escape(name)}</at> ' for oid, name in mentions)
    return json.dumps({"text": tags + text}, ensure_ascii=False)
