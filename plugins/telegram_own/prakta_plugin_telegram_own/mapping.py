"""Telethon messages and entities -> prakta_sdk messages.

Entities are read by attribute (``title``, ``broadcast``, ``first_name``)
rather than by Telethon class, so any Telethon object of the right shape works.
"""

from __future__ import annotations

from typing import Any

from prakta_sdk import InboundMessage

CHANNEL = "telegram_own"
#: Telegram's message text limit.
TEXT_LIMIT = 4096


def display_name(entity: Any) -> str:
    """``@handle`` when the user or chat has one, else the name or title."""
    if entity is None:
        return ""
    if getattr(entity, "username", None):
        return f"@{entity.username}"
    if getattr(entity, "title", None):
        return str(entity.title)
    parts = (getattr(entity, "first_name", None), getattr(entity, "last_name", None))
    return " ".join(p for p in parts if p) or str(getattr(entity, "id", ""))


def chat_kind(entity: Any) -> str | None:
    """``dm`` | ``group``, or ``None`` for a broadcast channel (not a conversation)."""
    if getattr(entity, "broadcast", False):
        return None
    return "group" if getattr(entity, "title", None) else "dm"


def _media(message: Any) -> str:
    file = getattr(message, "file", None)
    if getattr(message, "photo", None):
        return "[photo]"
    if getattr(message, "sticker", None):
        emoji = getattr(file, "emoji", None) or ""
        return f"[sticker {emoji}]" if emoji else "[sticker]"
    if getattr(message, "gif", None):
        return "[GIF]"
    if getattr(message, "video_note", None):
        return "[video message]"
    if getattr(message, "voice", None):
        return "[voice message]"
    if getattr(message, "video", None):
        return "[video]"
    if getattr(message, "audio", None):
        title = getattr(file, "title", None) or getattr(file, "name", None)
        return f"[audio: {title or 'untitled'}]"
    if getattr(message, "document", None):
        return f"[file: {getattr(file, 'name', None) or 'unnamed'}]"
    if geo := getattr(message, "geo", None):
        return f"[location {geo.lat},{geo.long}]"
    if contact := getattr(message, "contact", None):
        return f"[contact: {display_name(contact)}]"
    if poll := getattr(message, "poll", None):
        question = getattr(poll.poll, "question", "")
        return f"[poll: {getattr(question, 'text', question)}]"
    return ""


def message_text(message: Any) -> str:
    """The text a person sees, after a placeholder for media."""
    body = str(getattr(message, "message", None) or "")
    media = _media(message)
    return f"{media}\n{body}".strip() if media else body


def reply_target(message: Any, chat: Any) -> tuple[str, str, str]:
    """``(reply_to_id, topic_id, quote)`` from the reply header.

    In a forum every topic message points at the topic's first message;
    only one that also names a top id is an actual reply.
    """
    header = getattr(message, "reply_to", None)
    if header is None or getattr(header, "reply_to_msg_id", None) is None:
        return "", "", ""
    quote = str(getattr(header, "quote_text", None) or "")
    if getattr(chat, "forum", False) and getattr(header, "forum_topic", False):
        top = getattr(header, "reply_to_top_id", None)
        if top is None:
            return "", str(header.reply_to_msg_id), ""
        return str(header.reply_to_msg_id), str(top), quote
    return str(header.reply_to_msg_id), "", quote


def to_inbound(
    message: Any, *, chat: Any, sender: Any, replied_text: str = ""
) -> InboundMessage | None:
    """Normalize one Telethon ``Message``; ``None`` for service messages,
    broadcast channels and empty messages. ``replied_text`` is the text of
    the message it replies to, used when the reply has no quote of its own."""
    if getattr(message, "action", None) is not None:
        return None
    kind = chat_kind(chat)
    text = message_text(message)
    if kind is None or not text:
        return None
    reply_to_id, topic_id, quote = reply_target(message, chat)
    return InboundMessage(
        channel=CHANNEL,
        chat_id=str(message.chat_id),
        chat_title=display_name(chat),
        chat_kind=kind,
        sender_id=str(message.sender_id or getattr(sender, "id", None) or ""),
        sender_name=display_name(sender),
        is_owner=bool(message.out),
        text=text,
        message_id=str(message.id),
        reply_to_id=reply_to_id,
        quoted_text=(quote or replied_text) if reply_to_id else "",
        mentions_bot=bool(getattr(message, "mentioned", False)),
        topic_id=topic_id,
        at=message.date.isoformat() if message.date else "",
    )


def split_text(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    """Chunks of at most ``limit`` characters, cut at a line break when one
    is near the end."""
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", limit // 2, limit)
        cut = cut if cut > 0 else limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*chunks, text]
