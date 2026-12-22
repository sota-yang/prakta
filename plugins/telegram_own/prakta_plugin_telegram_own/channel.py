"""The owner's own Telegram account as a channel, through Telethon (MTProto)."""

from __future__ import annotations

import asyncio
import logging
import os
from collections import OrderedDict
from pathlib import Path
from typing import Any

import prakta_sdk
from prakta_sdk import Channel, OutboundMessage

from . import history
from .mapping import CHANNEL, TEXT_LIMIT, message_text, split_text, to_inbound

log = logging.getLogger("prakta_plugin_telegram_own")

API_ID_SECRET = "TELEGRAM_API_ID"
API_HASH_SECRET = "TELEGRAM_API_HASH"
SESSION_SECRET = "TELEGRAM_SESSION"
#: Telethon adds ``.session``.
SESSION_NAME = "account"
SOCKET_NAME = "history.sock"
_NAMES_CAP = 500


def default_data_dir(name: str = CHANNEL) -> Path:
    root = os.environ.get("PRAKTA_DATA_DIR") or "~/.prakta/data"
    return Path(root).expanduser() / "plugin-data" / name


class TelegramOwnChannel(Channel):
    """Every chat of the owner's account; the host decides what reaches an
    agent (the ``/ai`` rule for unregistered chats).

    ``data_dir`` holds the Telethon session file and the history socket.
    ``client`` replaces the Telethon client (tests).
    """

    name = CHANNEL
    supports_reply_to = True
    supports_mentions = True
    owner_account = True

    def __init__(self, *, data_dir: str | os.PathLike[str] | None = None, client: Any = None):
        self._data_dir = Path(data_dir) if data_dir else default_data_dir(self.name)
        self._given_client = client
        self._client: Any = client
        self._me: Any = None
        self._names: OrderedDict[str, str] = OrderedDict()

    # -- receiving -----------------------------------------------------------

    async def run(self, stop: Any) -> None:
        client = self._given_client or await self._make_client()
        if client is None:
            log.warning(
                "telegram_own: %s / %s are not set; the channel stays idle",
                API_ID_SECRET,
                API_HASH_SECRET,
            )
            await stop.wait()
            return
        from telethon import events

        await client.connect()
        try:
            if not await client.is_user_authorized():
                log.warning("telegram_own: not logged in; run prakta-telegram-login")
                await stop.wait()
                return
            self._protect_session()
            self._me = await client.get_me()
            self._client = client
            server = await history.serve(client, self._data_dir / SOCKET_NAME)
            builder = events.NewMessage()
            client.add_event_handler(self._on_event, builder)
            try:
                # Shielded: cancelling our wait must not cancel Telethon's future.
                lost = asyncio.shield(client.disconnected)
                stopped = asyncio.ensure_future(stop.wait())
                await asyncio.wait({lost, stopped}, return_when=asyncio.FIRST_COMPLETED)
                stopped.cancel()
                lost.cancel()
                if not stop.is_set():
                    raise ConnectionError("telegram_own: the connection to Telegram was lost")
            finally:
                client.remove_event_handler(self._on_event, builder)
                server.close()
                await server.wait_closed()
                (self._data_dir / SOCKET_NAME).unlink(missing_ok=True)
        finally:
            self._client = self._given_client
            await client.disconnect()

    async def _make_client(self) -> Any:
        host = prakta_sdk.get_host()
        api_id = await _secret(host, f"{self.name}:{API_ID_SECRET}")
        api_hash = await _secret(host, f"{self.name}:{API_HASH_SECRET}")
        if not (api_id and api_hash):
            return None
        session_text = await _secret(host, f"{self.name}:{SESSION_SECRET}")
        return make_client(self._data_dir, int(api_id), api_hash, session_text)

    def _protect_session(self) -> None:
        session = self._data_dir / f"{SESSION_NAME}.session"
        if session.exists():
            session.chmod(0o600)

    async def _on_event(self, event: Any) -> None:
        message = event.message
        try:
            chat = await message.get_chat()
            # An outgoing DM message names no sender: it is the owner.
            sender = await message.get_sender() or (self._me if message.out else None)
            replied = ""
            header = getattr(message, "reply_to", None)
            if header is not None and not getattr(header, "quote_text", None):
                reply = await message.get_reply_message()
                replied = message_text(reply) if reply is not None else ""
            msg = to_inbound(message, chat=chat, sender=sender, replied_text=replied)
        except Exception:
            log.exception("telegram_own: skipped message %s", getattr(message, "id", "?"))
            return
        if msg is None:
            return
        self._remember(msg.sender_id, sender)
        try:
            await prakta_sdk.inbound(msg)
        except Exception:
            log.exception("telegram_own: the host did not take message %s", msg.message_id)

    def _remember(self, user_id: str, user: Any) -> None:
        if not user_id or user is None or getattr(user, "title", None):
            return
        username = getattr(user, "username", None)
        shown = f"@{username}" if username else getattr(user, "first_name", None)
        if shown:
            self._names[user_id] = str(shown)
            self._names.move_to_end(user_id)
            while len(self._names) > _NAMES_CAP:
                self._names.popitem(last=False)

    # -- sending -------------------------------------------------------------

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg`` as the owner; a long text goes out in several
        messages and the first one's id is returned. A refused reply, topic or
        mention (a 400 from Telegram) is sent once more as plain text."""
        client = self._client
        if client is None:
            raise RuntimeError("telegram_own: the channel is not running")
        chat = int(msg.chat_id)
        prefix, entities = await self._mentions(client, msg.mention_ids)
        target = msg.reply_to_id or msg.topic_id
        first_id = ""
        for index, chunk in enumerate(split_text(msg.text, TEXT_LIMIT - len(prefix))):
            text = prefix + chunk if index == 0 else chunk
            extra: dict[str, Any] = {}
            if index == 0 and target:
                extra["reply_to"] = int(target)
            elif msg.topic_id:
                extra["reply_to"] = int(msg.topic_id)
            if index == 0 and entities:
                extra["formatting_entities"] = entities
            try:
                sent = await client.send_message(chat, text, **extra)
            except Exception as e:
                if getattr(e, "code", None) != 400 or not extra:
                    raise
                log.warning("telegram_own: send refused (%s); sending plain", e)
                sent = await client.send_message(chat, text)
            first_id = first_id or str(sent.id)
        return first_id

    async def _mentions(self, client: Any, user_ids: tuple[str, ...]) -> tuple[str, list[Any]]:
        if not user_ids:
            return "", []
        from telethon.tl.types import InputMessageEntityMentionName

        prefix, entities = "", []
        for user_id in user_ids:
            shown = self._names.get(user_id, "user")
            try:
                user = await client.get_input_entity(int(user_id))
            except (ValueError, TypeError):
                log.warning("telegram_own: cannot mention unknown user %s", user_id)
                continue
            entities.append(
                InputMessageEntityMentionName(
                    offset=_utf16_len(prefix), length=_utf16_len(shown), user_id=user
                )
            )
            prefix += f"{shown} "
        return prefix, entities


def make_client(data_dir: Path, api_id: int, api_hash: str, session_text: str = "") -> Any:
    """A Telethon client on the session secret, else on the session file in
    ``data_dir``."""
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    session: Any = StringSession(session_text) if session_text else str(data_dir / SESSION_NAME)
    return TelegramClient(session, api_id, api_hash, catch_up=True)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


async def _secret(host: Any, key: str) -> str:
    try:
        return await host.secret(key) or ""
    except KeyError:
        return ""
