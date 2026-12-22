"""Bot API ``Message`` <-> prakta_sdk messages."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from prakta_sdk import InboundMessage

CHANNEL = "telegram"
#: Bot API ``sendMessage`` text limit.
TEXT_LIMIT = 4096


@dataclass(frozen=True, slots=True)
class Bot:
    id: str
    username: str


def _utf16_slice(text: str, offset: int, length: int) -> str:
    """Entity offsets and lengths count UTF-16 code units."""
    raw = text.encode("utf-16-le")
    return raw[offset * 2 : (offset + length) * 2].decode("utf-16-le", errors="ignore")


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def display_name(user: dict[str, Any]) -> str:
    """``@handle`` when the user has one, else the full name."""
    if user.get("username"):
        return f"@{user['username']}"
    if user.get("title"):
        return str(user["title"])
    return " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p) or str(
        user.get("id", "")
    )


def _media(message: dict[str, Any]) -> str:
    if message.get("photo"):
        return "[photo]"
    if sticker := message.get("sticker"):
        return f"[sticker {sticker.get('emoji', '')}]".replace(" ]", "]")
    if doc := message.get("document"):
        return f"[file: {doc.get('file_name') or 'unnamed'}]"
    if message.get("animation"):
        return "[GIF]"
    if message.get("video"):
        return "[video]"
    if message.get("video_note"):
        return "[video message]"
    if message.get("voice"):
        return "[voice message]"
    if audio := message.get("audio"):
        return f"[audio: {audio.get('title') or audio.get('file_name') or 'untitled'}]"
    if loc := message.get("location"):
        return f"[location {loc.get('latitude')},{loc.get('longitude')}]"
    if contact := message.get("contact"):
        return f"[contact: {display_name(contact)}]"
    if poll := message.get("poll"):
        return f"[poll: {poll.get('question', '')}]"
    return ""


def message_text(message: dict[str, Any]) -> str:
    """The text a person sees: text or caption, after a placeholder for media."""
    body = str(message.get("text") or message.get("caption") or "")
    media = _media(message)
    return f"{media}\n{body}".strip() if media else body


def _mentions_bot(message: dict[str, Any], bot: Bot) -> bool:
    text = str(message.get("text") or message.get("caption") or "")
    entities = message.get("entities") or message.get("caption_entities") or ()
    handle = f"@{bot.username}".lower()
    for entity in entities:
        kind = entity.get("type")
        if kind == "text_mention" and str((entity.get("user") or {}).get("id")) == bot.id:
            return True
        if kind in ("mention", "bot_command"):
            word = _utf16_slice(text, int(entity["offset"]), int(entity["length"])).lower()
            if word == handle or (kind == "bot_command" and word.endswith(handle)):
                return True
    replied = message.get("reply_to_message") or {}
    return str((replied.get("from") or {}).get("id", "")) == bot.id


def _reply(message: dict[str, Any]) -> tuple[str, str]:
    """``(reply_to_id, quoted_text)``; the implicit reply every forum topic
    message carries to the topic's creation message is not a reply."""
    replied = message.get("reply_to_message")
    quote = str((message.get("quote") or {}).get("text") or "")
    if not replied:
        return "", quote
    if message.get("is_topic_message") and replied.get("message_id") == message.get(
        "message_thread_id"
    ):
        return "", ""
    return str(replied["message_id"]), quote or message_text(replied)


def to_inbound(message: dict[str, Any], *, bot: Bot, owner_id: str) -> InboundMessage | None:
    """Normalize one Bot API ``Message``; ``None`` for what is not a
    conversation message (channel posts, service messages, the bot's own)."""
    chat = message.get("chat") or {}
    if chat.get("type") not in ("private", "group", "supergroup"):
        return None
    text = message_text(message)
    if not text:
        return None
    sender = message.get("sender_chat") or message.get("from") or {}
    sender_id = str(sender.get("id", ""))
    if sender_id == bot.id:
        return None
    private = chat["type"] == "private"
    reply_to_id, quoted = _reply(message)
    return InboundMessage(
        channel=CHANNEL,
        chat_id=str(chat["id"]),
        chat_title=display_name(sender) if private else str(chat.get("title") or ""),
        chat_kind="dm" if private else "group",
        sender_id=sender_id,
        sender_name=display_name(sender),
        is_owner=bool(owner_id) and sender_id == owner_id,
        text=text,
        message_id=str(message["message_id"]),
        reply_to_id=reply_to_id,
        quoted_text=quoted,
        mentions_bot=_mentions_bot(message, bot),
        topic_id=str(message["message_thread_id"]) if message.get("is_topic_message") else "",
        at=datetime.fromtimestamp(int(message.get("date") or 0), UTC).isoformat(),
        raw=message,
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
