"""Feishu messages -> prakta_sdk messages: the events the bot gets, and the
items the owner's account reads. The two spell ids differently."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from prakta_sdk import InboundFile, InboundMessage

from .content import content_files, content_text

CHANNEL = "feishu"
OWN_CHANNEL = "feishu_own"


def sender_ids(event: dict[str, Any]) -> dict[str, str]:
    ids = (event.get("sender") or {}).get("sender_id") or {}
    return {k: str(v) for k, v in ids.items() if v}


def item_sender(item: dict[str, Any]) -> str:
    return str((item.get("sender") or {}).get("id") or "")


def item_text(item: dict[str, Any]) -> str:
    return content_text(
        str(item.get("msg_type") or ""),
        str((item.get("body") or {}).get("content") or ""),
        item.get("mentions"),
    )


def reply_target(message: dict[str, Any]) -> tuple[str, str]:
    """``(reply_to_id, topic_id)``. Inside a thread (a topic) the topic is
    the root message, and answering the root itself is being in the topic,
    not a reply."""
    root, parent = str(message.get("root_id") or ""), str(message.get("parent_id") or "")
    if not message.get("thread_id"):
        return parent, ""
    return ("" if parent == root else parent), root or str(message.get("message_id") or "")


def _at(message: dict[str, Any]) -> str:
    return datetime.fromtimestamp(int(message.get("create_time") or 0) / 1000, UTC).isoformat()


def event_inbound(
    event: dict[str, Any],
    *,
    bot_open_id: str,
    owner_id: str,
    chat_title: str = "",
    sender_name: str = "",
    quoted_text: str = "",
    quoted_files: tuple[InboundFile, ...] = (),
) -> InboundMessage | None:
    """The ``event`` part of an ``im.message.receive_v1`` payload; ``None``
    for the bot's own and for system messages. The names and what is quoted come from API
    lookups the caller makes."""
    message = event.get("message") or {}
    ids = sender_ids(event)
    sender_id = ids.get("open_id", "")
    if not message.get("message_id") or (bot_open_id and sender_id == bot_open_id):
        return None
    kind, content = str(message.get("message_type") or ""), str(message.get("content") or "")
    if kind == "system":
        return None
    mentions = message.get("mentions") or []
    text = content_text(kind, content, mentions)
    if not text:
        return None
    reply_to, topic_id = reply_target(message)
    private = message.get("chat_type") == "p2p"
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
        at=_at(message),
        files=(*content_files(str(message["message_id"]), kind, content), *quoted_files),
        raw=event,
    )


def item_inbound(
    item: dict[str, Any],
    *,
    me: str,
    chat_title: str,
    chat_kind: str,
    sender_name: str = "",
    quoted_text: str = "",
) -> InboundMessage | None:
    """One item of ``GET /im/v1/messages``; ``None`` for system and recalled
    messages. ``me`` is the owner's open_id: their messages are the owner's,
    and mentioning them is what ``mentions_bot`` means on an owner account."""
    if item.get("deleted") or item.get("msg_type") == "system" or not item.get("message_id"):
        return None
    text = item_text(item)
    if not text:
        return None
    sender = item_sender(item)
    reply_to, topic_id = reply_target(item)
    mentioned = {str(m.get("id") or "") for m in item.get("mentions") or ()}
    return InboundMessage(
        channel=OWN_CHANNEL,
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
        at=_at(item),
        raw=item,
    )
