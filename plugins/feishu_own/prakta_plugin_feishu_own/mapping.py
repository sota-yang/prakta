"""Feishu message items (``GET /im/v1/messages``) -> prakta_sdk messages."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from html import escape
from typing import Any

from prakta_sdk import InboundMessage

CHANNEL = "feishu_own"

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


def item_text(item: dict[str, Any]) -> str:
    return content_text(
        str(item.get("msg_type") or ""),
        str((item.get("body") or {}).get("content") or ""),
        item.get("mentions"),
    )


def reply_target(item: dict[str, Any]) -> tuple[str, str]:
    """``(reply_to_id, topic_id)``. Inside a thread (a topic) the topic is
    the root message, and answering the root itself is being in the topic,
    not a reply."""
    root, parent = str(item.get("root_id") or ""), str(item.get("parent_id") or "")
    if not item.get("thread_id"):
        return parent, ""
    return ("" if parent == root else parent), root or str(item.get("message_id") or "")


def sender_id(item: dict[str, Any]) -> str:
    return str((item.get("sender") or {}).get("id") or "")


def to_inbound(
    item: dict[str, Any],
    *,
    me: str,
    chat_title: str,
    chat_kind: str,
    sender_name: str = "",
    quoted_text: str = "",
) -> InboundMessage | None:
    """Normalize one message item; ``None`` for system and recalled messages.
    ``me`` is the owner's open_id: their messages are the owner's, and
    mentioning them is what ``mentions_bot`` means on an owner account."""
    if item.get("deleted") or item.get("msg_type") == "system" or not item.get("message_id"):
        return None
    text = item_text(item)
    if not text:
        return None
    sender = sender_id(item)
    reply_to, topic_id = reply_target(item)
    mentioned = {str(m.get("id") or "") for m in item.get("mentions") or ()}
    created = int(item.get("create_time") or 0) / 1000
    return InboundMessage(
        channel=CHANNEL,
        chat_id=str(item.get("chat_id") or ""),
        chat_title=chat_title or ("" if sender == me else sender_name or sender),
        chat_kind=chat_kind,
        sender_id=sender,
        sender_name=sender_name or sender,
        is_owner=bool(me) and sender == me,
        text=text,
        message_id=str(item["message_id"]),
        reply_to_id=reply_to,
        quoted_text=quoted_text if reply_to else "",
        mentions_bot=bool(me) and me in mentioned,
        topic_id=topic_id,
        at=datetime.fromtimestamp(created, UTC).isoformat(),
        raw=item,
    )


def text_content(text: str, mentions: Sequence[tuple[str, str]] = ()) -> str:
    """A ``text`` message body: ``<at>`` tags for ``(open_id, name)`` first."""
    tags = "".join(f'<at user_id="{escape(oid)}">{escape(name)}</at> ' for oid, name in mentions)
    return json.dumps({"text": tags + text}, ensure_ascii=False)
