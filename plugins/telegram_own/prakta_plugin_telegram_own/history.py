"""History and search over the running account, served on a Unix socket.

The ``prakta-telegram-history`` command (:mod:`.history_client`) asks the
channel instead of opening the account itself: a Telethon session must not
be used by two connections at once, and the command then needs no secrets.
The protocol is one JSON request line and one JSON response line.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from .mapping import chat_kind, display_name, message_text

log = logging.getLogger("prakta_plugin_telegram_own")

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
_DIALOG_SCAN = 500


async def serve(client: Any, path: Path) -> asyncio.Server:
    """Answer history requests on the Unix socket ``path`` (owner-only)."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.unlink(missing_ok=True)

    async def connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await reader.readline()
            try:
                request = json.loads(line)
                response = await answer(client, request if isinstance(request, dict) else {})
            except ValueError as e:
                response = {"ok": False, "error": f"bad request: {e}"}
            writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_unix_server(connection, path=str(path))
    os.chmod(path, 0o600)
    return server


async def answer(client: Any, request: dict[str, Any]) -> dict[str, Any]:
    """One request: ``{"op": "chats"}`` lists chats; otherwise ``chat`` (id,
    @username, link or title) with optional ``limit``, ``search`` and
    ``before`` (a message id) returns messages, oldest first."""
    limit = max(1, min(int(request.get("limit") or DEFAULT_LIMIT), MAX_LIMIT))
    try:
        if request.get("op") == "chats":
            return {"ok": True, "chats": await _chats(client, limit)}
        entity = await resolve_chat(client, str(request.get("chat") or ""))
        messages = [
            await _message(m)
            async for m in client.iter_messages(
                entity,
                limit=limit,
                search=request.get("search") or None,
                max_id=int(request.get("before") or 0),
            )
            if getattr(m, "action", None) is None
        ]
    except LookupError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        log.warning("telegram_own: history request failed", exc_info=True)
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return {
        "ok": True,
        "chat": {"id": str(_peer_id(entity)), "title": display_name(entity)},
        "messages": messages[::-1],
    }


async def resolve_chat(client: Any, ref: str) -> Any:
    """A numeric id, an @username / t.me link / phone, or a chat title
    (exact, else a unique substring of the titles of recent chats)."""
    ref = ref.strip()
    if not ref:
        raise LookupError("name a chat: an id, @username or title")
    if re.fullmatch(r"-?\d+", ref):
        return await client.get_entity(int(ref))
    if " " not in ref:
        try:
            return await client.get_entity(ref)
        except Exception:
            log.debug("telegram_own: %r is not a username or link", ref, exc_info=True)
    wanted = ref.lstrip("@").lower()
    found = [
        d async for d in client.iter_dialogs(limit=_DIALOG_SCAN) if wanted in (d.name or "").lower()
    ]
    picked = [d for d in found if d.name.lower() == wanted] or found
    if len(picked) == 1:
        return picked[0].entity
    if not picked:
        raise LookupError(f"no chat matches {ref!r}")
    listed = ", ".join(f"{d.name} ({d.id})" for d in picked[:10])
    raise LookupError(f"several chats match {ref!r}: {listed}; pass the id")


async def _chats(client: Any, limit: int) -> list[dict[str, Any]]:
    return [
        {"id": str(d.id), "title": d.name, "kind": chat_kind(d.entity) or "channel"}
        async for d in client.iter_dialogs(limit=limit)
    ]


async def _message(message: Any) -> dict[str, Any]:
    sender = getattr(message, "sender", None)
    if sender is None and message.sender_id is not None:
        sender = await message.get_sender()
    header = getattr(message, "reply_to", None)
    return {
        "id": message.id,
        "at": message.date.isoformat() if message.date else "",
        "sender_id": str(message.sender_id or ""),
        "sender": display_name(sender),
        "out": bool(message.out),
        "text": message_text(message),
        "reply_to": getattr(header, "reply_to_msg_id", None),
    }


def _peer_id(entity: Any) -> int:
    from telethon import utils

    return utils.get_peer_id(entity)
