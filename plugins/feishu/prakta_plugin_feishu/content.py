# ruff: noqa: RUF001
"""What a Feishu message body says and carries, and the bodies we send."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from html import escape
from typing import Any

from prakta_sdk import InboundFile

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
#: The platform's limit for a rich text or a card is 30 KB.
RICH_LIMIT = 28_000


def _load(content: str) -> dict[str, Any]:
    try:
        body = json.loads(content or "{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _paragraphs(post: dict[str, Any]) -> tuple[str, list[list[dict[str, Any]]]]:
    if "content" not in post:  # keyed by locale: zh_cn, en_us, ...
        post = next((v for v in post.values() if isinstance(v, dict)), {})
    return str(post.get("title") or ""), list(post.get("content") or ())


def _post_text(post: dict[str, Any], names: dict[str, str]) -> str:
    title, paragraphs = _paragraphs(post)
    lines = []
    for paragraph in paragraphs:
        parts = []
        for node in paragraph:
            tag = node.get("tag")
            if tag in ("text", "a", "code_block", "md"):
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
    return "\n".join([title, *lines] if title else lines).strip()


def content_text(message_type: str, content: str, mentions: list[dict[str, Any]] | None) -> str:
    """The text a person sees for a message body, with ``@_user_1`` keys
    replaced by the names they stand for."""
    body = _load(content)
    names = {m["key"]: f"@{m.get('name') or 'someone'}" for m in mentions or () if m.get("key")}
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


def content_files(message_id: str, message_type: str, content: str) -> tuple[InboundFile, ...]:
    """The pictures and files of a message body; an id is what the platform's
    download wants: ``<message id>/<type>/<key>``."""
    body = _load(content)

    def file(kind: str, key: object, name: str) -> InboundFile:
        return InboundFile(f"{message_id}/{kind}/{key}", name)

    if message_type == "post":
        nodes = [node for paragraph in _paragraphs(body)[1] for node in paragraph]
        images = [n["image_key"] for n in nodes if n.get("tag") == "img" and n.get("image_key")]
        return tuple(file("image", key, f"image-{n}.png") for n, key in enumerate(images, 1))
    if message_type == "image" and body.get("image_key"):
        return (file("image", body["image_key"], "image.png"),)
    if message_type in ("file", "audio", "media") and body.get("file_key"):
        name = str(body.get("file_name") or {"audio": "voice.opus"}.get(message_type, "file"))
        return (file("file", body["file_key"], name),)
    return ()


# -- what we send ------------------------------------------------------------


def text_content(text: str, mentions: Sequence[tuple[str, str]] = ()) -> str:
    """A ``text`` message body: ``<at>`` tags for ``(open_id, name)`` first."""
    tags = "".join(f'<at user_id="{escape(oid)}">{escape(name)}</at> ' for oid, name in mentions)
    return json.dumps({"text": tags + text}, ensure_ascii=False)


_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$|^\s*\|\s*:?-+:?\s*\|\s*$")


def markdown(text: str) -> str:
    """Markdown as Feishu shows it in a message: its headings are huge there
    and tables are not drawn, so they become bold lines and lists."""
    out: list[str] = []
    fenced = False
    lines = text.splitlines()
    at = 0
    while at < len(lines):
        line = lines[at]
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            if heading := _HEADING.match(line):
                line = f"**{heading[1].replace('**', '')}**"
            elif "|" in line and at + 1 < len(lines) and _TABLE_RULE.match(lines[at + 1]):
                end = at + 2
                while end < len(lines) and "|" in lines[end]:
                    end += 1
                out += _table(line, lines[at + 2 : end])
                at = end
                continue
        out.append(line)
        at += 1
    return "\n".join(out)


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _table(head: str, rows: list[str]) -> list[str]:
    titles = _cells(head)
    out = []
    for row in rows:
        first, *rest = _cells(row)
        told = [
            f"{title}：{cell}" if title else cell
            for title, cell in zip(titles[1:], rest, strict=False)
            if cell
        ]
        out.append(f"- **{first}**" + (f"  {'；'.join(told)}" if told else ""))
    return out


def post_content(text: str, mentions: Sequence[tuple[str, str]] = ()) -> str:
    """A ``post`` message body showing Markdown."""
    paragraphs: list[list[dict[str, str]]] = [[{"tag": "md", "text": markdown(text)}]]
    if mentions:
        paragraphs.insert(0, [{"tag": "at", "user_id": open_id} for open_id, _ in mentions])
    return json.dumps({"zh_cn": {"content": paragraphs}}, ensure_ascii=False)


def card_content(text: str, buttons: Sequence[Sequence[tuple[str, str]]] = ()) -> str:
    """A card: Markdown with a button under it for each ``(label, data)``."""
    elements: list[dict[str, Any]] = [{"tag": "markdown", "content": markdown(text)}]
    elements += [
        {
            "tag": "button",
            "text": {"tag": "plain_text", "content": label},
            "width": "fill",
            "behaviors": [{"type": "callback", "value": {"data": data}}],
        }
        for row in buttons
        for label, data in row
    ]
    card = {"schema": "2.0", "config": {"update_multi": True}, "body": {"elements": elements}}
    return json.dumps(card, ensure_ascii=False)
