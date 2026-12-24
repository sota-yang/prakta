"""Fakes for the Telegram own-account channel.

Messages and entities are real Telethon TL objects written by hand; the fake
client stands in for ``TelegramClient`` (connection, entity lookups, the
event handler, history iteration and sending).
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import tempfile
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from telethon import utils
from telethon.tl import types

import prakta_sdk
from prakta_plugin_telegram_own import TelegramOwnChannel

T0 = datetime(2026, 12, 17, 6, 0, tzinfo=UTC)
_EMPTY = types.ChatPhotoEmpty()

OWNER = types.User(id=1001, is_self=True, first_name="Owner", username="the_owner", access_hash=11)
USER1 = types.User(id=3003, first_name="User1", username="user1", access_hash=33)
USER4 = types.User(id=2002, first_name="User4", last_name="T", access_hash=22)
GROUP = types.Channel(
    id=1234567890, title="relaydesk users", photo=_EMPTY, date=None, megagroup=True, access_hash=44
)
FORUM = types.Channel(
    id=987654321,
    title="relay forum",
    photo=_EMPTY,
    date=None,
    megagroup=True,
    forum=True,
    access_hash=55,
)
FAMILY = types.Chat(
    id=555, title="family", photo=_EMPTY, participants_count=3, date=None, version=1
)
NEWS = types.Channel(
    id=777, title="relay news", photo=_EMPTY, date=None, broadcast=True, access_hash=66
)
ENTITIES: dict[int, Any] = {
    utils.get_peer_id(e): e for e in (OWNER, USER1, USER4, GROUP, FORUM, FAMILY, NEWS)
}


def _message(
    id: int, peer: Any, text: str = "", *, sender: Any = None, minutes: int = 0, **kw: Any
) -> Any:
    return types.Message(
        id=id,
        peer_id=peer,
        date=T0 + timedelta(minutes=minutes),
        message=text,
        from_id=types.PeerUser(sender.id) if sender is not None else None,
        **kw,
    )


def _reply(msg_id: int, **kw: Any) -> Any:
    return types.MessageReplyHeader(reply_to_msg_id=msg_id, **kw)


def _document(*attributes: Any) -> Any:
    return types.MessageMediaDocument(
        document=types.Document(
            id=1,
            access_hash=1,
            file_reference=b"",
            date=T0,
            mime_type="application/octet-stream",
            size=10,
            dc_id=1,
            attributes=list(attributes),
        )
    )


IN_GROUP = types.PeerChannel(GROUP.id)
IN_FORUM = types.PeerChannel(FORUM.id)
MESSAGES: dict[str, Any] = {
    "dm_in": _message(12, types.PeerUser(USER4.id), "明天下午的评审会你能来吗", minutes=1),
    "dm_out": _message(13, types.PeerUser(USER4.id), "/ai 帮我看下日程", out=True, minutes=2),
    "group_plain": _message(301, IN_GROUP, "502 since noon", sender=USER1, minutes=3),
    "group_mention": _message(
        302, IN_GROUP, "@the_owner please look", sender=USER1, mentioned=True, minutes=4
    ),
    "group_out": _message(303, IN_GROUP, "on it /ai", sender=OWNER, out=True, minutes=5),
    "reply_quote": _message(
        304,
        IN_GROUP,
        "same here",
        sender=USER4,
        reply_to=_reply(301, quote=True, quote_text="502"),
        minutes=6,
    ),
    "reply_fetch": _message(
        305, IN_GROUP, "this one", sender=USER4, reply_to=_reply(301), minutes=7
    ),
    "topic_root": _message(400, IN_FORUM, "billing", sender=OWNER, out=True, minutes=8),
    "topic_message": _message(
        410, IN_FORUM, "billing question", sender=USER1, reply_to=_reply(400, forum_topic=True)
    ),
    "topic_reply": _message(
        411,
        IN_FORUM,
        "me too",
        sender=USER4,
        reply_to=_reply(410, forum_topic=True, reply_to_top_id=400),
    ),
    "basic_group": _message(21, types.PeerChat(FAMILY.id), "dinner?", sender=USER4),
    "photo": _message(
        306,
        IN_GROUP,
        "see screenshot",
        sender=USER1,
        media=types.MessageMediaPhoto(
            photo=types.Photo(id=1, access_hash=1, file_reference=b"", date=T0, sizes=[], dc_id=1)
        ),
    ),
    "sticker": _message(
        307,
        IN_GROUP,
        sender=USER1,
        media=_document(
            types.DocumentAttributeSticker(alt="👍", stickerset=types.InputStickerSetEmpty()),
            types.DocumentAttributeImageSize(w=512, h=512),
        ),
    ),
    "document": _message(
        308, IN_GROUP, sender=USER1, media=_document(types.DocumentAttributeFilename("trace.log"))
    ),
    "service": types.MessageService(
        id=309,
        peer_id=IN_GROUP,
        date=T0,
        action=types.MessageActionChatAddUser(users=[USER4.id]),
        from_id=types.PeerUser(USER1.id),
    ),
    "news": _message(5, types.PeerChannel(NEWS.id), "release notes"),
}


class FakeMessage:
    """A TL message plus the client-backed getters Telethon adds."""

    def __init__(self, tl: Any, client: FakeClient) -> None:
        self._tl = tl
        self._client = client

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tl, name)

    @property
    def sender(self) -> Any:
        return self._client.entities.get(self._tl.sender_id)

    async def get_chat(self) -> Any:
        return self._client.entities[self._tl.chat_id]

    async def get_sender(self) -> Any:
        return self.sender

    async def get_reply_message(self) -> Any:
        self._client.reply_fetches += 1
        found = self._client.find(self._tl.chat_id, self._tl.reply_to.reply_to_msg_id)
        return FakeMessage(found, self._client) if found is not None else None


class FakeClient:
    def __init__(self, *, authorized: bool = True) -> None:
        self.entities = dict(ENTITIES)
        self.messages = list(MESSAGES.values())
        self.authorized = authorized
        self.handlers: list[Any] = []
        self.ready = asyncio.Event()
        self.disconnected: asyncio.Future[None] | None = None
        self.disconnects = 0
        self.reply_fetches = 0
        self.sent: list[tuple[Any, str, dict[str, Any]]] = []
        self.send_errors: list[Exception] = []
        self.next_id = 900

    async def connect(self) -> None:
        self.disconnected = asyncio.get_running_loop().create_future()

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def get_me(self) -> Any:
        return OWNER

    def add_event_handler(self, callback: Any, builder: Any) -> None:
        self.handlers.append(callback)
        self.ready.set()

    def remove_event_handler(self, callback: Any, builder: Any) -> None:
        self.handlers.remove(callback)

    async def disconnect(self) -> None:
        self.disconnects += 1

    def find(self, chat_id: int, message_id: int) -> Any:
        return next((m for m in self.messages if m.chat_id == chat_id and m.id == message_id), None)

    async def emit(self, *names: str) -> None:
        for name in names:
            for handler in list(self.handlers):
                await handler(SimpleNamespace(message=FakeMessage(MESSAGES[name], self)))

    async def get_entity(self, ref: Any) -> Any:
        if isinstance(ref, int):
            if ref in self.entities:
                return self.entities[ref]
        else:
            name = str(ref).removeprefix("https://t.me/").lstrip("@")
            for entity in self.entities.values():
                if getattr(entity, "username", None) == name:
                    return entity
        raise ValueError(f"Cannot find any entity corresponding to {ref!r}")

    async def get_input_entity(self, peer: int) -> Any:
        entity = await self.get_entity(peer)
        return types.InputUser(user_id=entity.id, access_hash=entity.access_hash)

    async def iter_dialogs(self, limit: int | None = None) -> AsyncIterator[Any]:
        dialogs = [(i, e) for i, e in self.entities.items() if e is not OWNER][:limit]
        for marked, entity in dialogs:
            name = getattr(entity, "title", None) or " ".join(
                p for p in (entity.first_name, entity.last_name) if p
            )
            yield SimpleNamespace(id=marked, name=name, entity=entity)

    async def iter_messages(
        self, entity: Any, limit: int | None = None, search: str | None = None, max_id: int = 0
    ) -> AsyncIterator[Any]:
        chat_id = utils.get_peer_id(entity)
        found = [
            m
            for m in self.messages
            if m.chat_id == chat_id
            and (not search or search.lower() in (m.message or "").lower())
            and (not max_id or m.id < max_id)
        ]
        for message in sorted(found, key=lambda m: m.id, reverse=True)[:limit]:
            yield FakeMessage(message, self)

    async def send_message(self, entity: Any, text: str, **kw: Any) -> Any:
        self.sent.append((entity, text, kw))
        if self.send_errors:
            raise self.send_errors.pop(0)
        self.next_id += 1
        return SimpleNamespace(id=self.next_id)


class FakeHost:
    def __init__(self) -> None:
        self.received: list[prakta_sdk.InboundMessage] = []
        self.callbacks: list[prakta_sdk.CallbackEvent] = []
        self.secrets: dict[str, str] = {}

    async def inbound(self, msg: prakta_sdk.InboundMessage) -> bool:
        self.received.append(msg)
        return True

    async def callback(self, event: prakta_sdk.CallbackEvent) -> prakta_sdk.CallbackResult:
        self.callbacks.append(event)
        return prakta_sdk.CallbackResult()

    async def send(self, msg: prakta_sdk.OutboundMessage) -> str:
        raise AssertionError("the channel never sends through the host")

    async def settings(self, channel: str) -> dict[str, Any]:
        return {}

    async def secret(self, key: str) -> str:
        return self.secrets[key]


class Harness:
    messages = MESSAGES

    def __init__(self, host: FakeHost, data_dir: Path) -> None:
        self.host = host
        self.data_dir = data_dir
        self.client = FakeClient()
        self.channel = TelegramOwnChannel(data_dir=data_dir, client=self.client)

    @property
    def socket(self) -> Path:
        return self.data_dir / "history.sock"

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[FakeClient]:
        stop = asyncio.Event()
        task = asyncio.create_task(self.channel.run(stop))
        await asyncio.wait_for(self.client.ready.wait(), 5)
        try:
            yield self.client
        finally:
            stop.set()
            await asyncio.wait_for(task, 5)

    async def receive(self, *names: str) -> list[prakta_sdk.InboundMessage]:
        async with self.running() as client:
            await client.emit(*names)
        return self.host.received

    async def one(self, name: str) -> prakta_sdk.InboundMessage:
        [msg] = await self.receive(name)
        return msg


@pytest.fixture
def host() -> Iterator[FakeHost]:
    fake = FakeHost()
    prakta_sdk.set_host(fake)
    yield fake
    prakta_sdk.set_host(None)


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """A short data dir: a Unix socket path must stay under ~100 bytes."""
    path = Path(tempfile.mkdtemp(prefix="tgo-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def own(host: FakeHost, short_dir: Path) -> Harness:
    return Harness(host, short_dir)
