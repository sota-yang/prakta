# ruff: noqa: RUF001
"""The Feishu / Lark bot channel: long-connection events in, Open API sends out."""

from __future__ import annotations

import contextlib
import json
import logging
import os
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

import prakta_sdk
from prakta_sdk import Channel, InboundFile, InboundMessage, OutboundMessage

from . import lark_cli
from .api import FeishuApi, FeishuError, LarkApi
from .content import (
    RICH_LIMIT,
    card_content,
    content_files,
    content_text,
    post_content,
    text_content,
)
from .events import CARD_ACTION_EVENT, MESSAGE_EVENT, EventSource, LongConnection
from .mapping import CHANNEL, event_inbound, reply_target, sender_ids

log = logging.getLogger("prakta_plugin_feishu")

APP_ID_SECRET = "FEISHU_APP_ID"
APP_SECRET_SECRET = "FEISHU_APP_SECRET"
#: Put on a message once a Bot is at work on it.
TAKEN = "OnIt"
_CACHE_CAP = 1000
_PENDING_CAP = 20


class _Cache[T](OrderedDict[str, T]):
    def put(self, key: str, value: T) -> T:
        self[key] = value
        self.move_to_end(key)
        while len(self) > _CACHE_CAP:
            self.popitem(last=False)
        return value


class FeishuChannel(Channel):
    """A Feishu / Lark app bot in groups and DMs.

    It keeps a small durable pending-message queue under its plugin data dir.
    Feishu's WebSocket event model offers no Telegram-style update offset or
    replay guarantee, so persistence happens before ``prakta_sdk.inbound``
    and the platform is not promised an ack until that write succeeds.
    """

    name = CHANNEL
    supports_reply_to = True
    supports_mentions = True
    owner_account = False

    def __init__(
        self,
        *,
        data_dir: str | os.PathLike[str] | None = None,
        api: FeishuApi | None = None,
        events: EventSource | None = None,
        run_command: lark_cli.Runner = lark_cli.run_command,
    ) -> None:
        root = os.environ.get("PRAKTA_DATA_DIR") or "~/.prakta/data"
        self._data_dir = (
            Path(data_dir) if data_dir else Path(root).expanduser() / "plugin-data" / self.name
        )
        self._given_api = api
        self._given_events = events
        self._run_command = run_command
        self._api: FeishuApi | None = api
        self._pending: list[dict[str, Any]] = []
        self._bot_open_id = ""
        self._owner_id = ""
        self._users: _Cache[str] = _Cache()
        self._chats: _Cache[str] = _Cache()
        #: Cards with buttons nobody pressed yet: their text and buttons.
        self._cards: _Cache[tuple[str, dict[str, str]]] = _Cache()

    async def wanted(self, ctx: prakta_sdk.PluginContext) -> bool:
        return bool(await ctx.secret(APP_ID_SECRET) and await ctx.secret(APP_SECRET_SECRET))

    # -- receiving -----------------------------------------------------------

    async def run(self, stop: Any) -> None:
        host = prakta_sdk.get_host()
        app_id = await _secret(host, f"{self.name}:{APP_ID_SECRET}")
        app_secret = await _secret(host, f"{self.name}:{APP_SECRET_SECRET}")
        settings = await host.settings(self.name)
        self._owner_id = str(settings.get("owner_id") or "").strip()
        domain = str(settings.get("domain") or "feishu")
        api = self._given_api or LarkApi(app_id, app_secret, domain=domain)
        events = self._given_events or LongConnection(app_id, app_secret, domain=domain)
        info = await api.request("GET", "/open-apis/bot/v3/info")
        self._bot_open_id = str((info.get("bot") or {}).get("open_id") or "")
        await lark_cli.keep_bot_profile(
            app_id,
            app_secret,
            brand=domain,
            command=str(settings.get("lark_cli") or "lark-cli"),
            run=self._run_command,
        )
        self._api = api
        self._pending = self._load_pending()
        await self._retry_pending()
        try:
            await events.run(self._on_event, stop)
        finally:
            self._api = self._given_api

    @property
    def _pending_path(self) -> Path:
        return self._data_dir / "pending.json"

    def _load_pending(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self._pending_path.read_text())
        except (OSError, ValueError):
            return []
        return list(data.get("pending") or []) if isinstance(data, dict) else []

    def _save_pending(self) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._pending_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"pending": self._pending}, ensure_ascii=False))
        with contextlib.suppress(OSError):
            tmp.chmod(0o600)
        tmp.replace(self._pending_path)

    async def _retry_pending(self) -> None:
        if not self._pending:
            return
        left = []
        for item in self._pending:
            try:
                files = tuple(InboundFile(**file) for file in item.get("files") or ())
                await prakta_sdk.inbound(InboundMessage(**{**item, "files": files}))
            except Exception:
                log.warning(
                    "feishu: message %s still waiting", item.get("message_id"), exc_info=True
                )
                left.append(item)
        self._pending = left
        self._save_pending()

    async def _on_event(self, payload: dict[str, Any]) -> None:
        header = payload.get("header") or {}
        event_type = str(header.get("event_type") or payload.get("type") or MESSAGE_EVENT)
        if event_type == CARD_ACTION_EVENT:
            await self._on_card_action(payload)
            return
        if event_type != MESSAGE_EVENT:
            return
        event = payload.get("event") or {}
        message = event.get("message") or {}
        try:
            sender = sender_ids(event).get("open_id", "")
            reply_to, _ = reply_target(message)
            quoted, quoted_files = await self._message(reply_to) if reply_to else ("", ())
            msg = event_inbound(
                event,
                bot_open_id=self._bot_open_id,
                owner_id=self._owner_id,
                chat_title=""
                if message.get("chat_type") == "p2p"
                else await self._chat_name(str(message.get("chat_id") or "")),
                sender_name=await self._user_name(sender),
                quoted_text=quoted,
                quoted_files=quoted_files,
            )
        except Exception:
            log.exception("feishu: skipped message %s", message.get("message_id"))
            return
        if msg is None:
            return
        try:
            taken = await prakta_sdk.inbound(msg)
        except Exception:
            log.exception("feishu: the host did not take message %s", msg.message_id)
            # Persist before returning from the event handler. The WebSocket
            # dispatcher currently acks independently, so this is local crash
            # recovery, not a provider replay/ack guarantee.
            self._pending = [*self._pending, asdict(msg)][-_PENDING_CAP:]
            with contextlib.suppress(OSError):
                self._save_pending()
            return
        if taken:
            await self._react(msg.message_id)

    async def _react(self, message_id: str) -> None:
        assert self._api is not None
        path = f"/open-apis/im/v1/messages/{quote(message_id)}/reactions"
        try:
            await self._api.request("POST", path, body={"reaction_type": {"emoji_type": TAKEN}})
        except Exception as e:  # noqa: BLE001 - the answer comes all the same
            log.debug("feishu: no reaction on %s (%s)", message_id, e)

    async def fetch(self, msg: InboundMessage, file: InboundFile) -> bytes:
        if self._api is None:
            raise RuntimeError("feishu: the channel is not running")
        message_id, kind, key = file.id.split("/", 2)
        path = f"/open-apis/im/v1/messages/{quote(message_id)}/resources/{quote(key)}"
        return await self._api.download(path, query={"type": kind})

    async def _on_card_action(self, payload: dict[str, Any]) -> None:
        """Route ``card.action.trigger`` using its verified operator/context.

        The installed lark-oapi model exposes these as
        ``event.operator.open_id`` and ``event.context.open_chat_id`` /
        ``open_message_id``. Group authorization stays with the host.
        """
        event = payload.get("event") or {}
        operator = event.get("operator") or {}
        context = event.get("context") or {}
        action = event.get("action") or {}
        data = _callback_data(action.get("value"))
        if not data:
            return
        user_id = str(operator.get("open_id") or "")
        chat_id = str(context.get("open_chat_id") or "")
        message_id = str(context.get("open_message_id") or "")
        try:
            result = await prakta_sdk.callback(
                prakta_sdk.CallbackEvent(
                    data=data,
                    channel=self.name,
                    chat_id=chat_id,
                    user_id=user_id,
                    message_id=message_id,
                    is_owner=bool(self._owner_id and user_id == self._owner_id),
                )
            )
        except Exception:
            log.exception("feishu: the host did not take card callback %s", data)
            return
        if result is not None and result.clear and message_id in self._cards:
            text, labels = self._cards.pop(message_id)
            await self._settle_card(message_id, f"{text}\n\n**已选择：{labels.get(data, '')}**")
        # Feishu's callback response was already acknowledged by the long
        # connection. Send a visible failure through the same chat; successful
        # answers are idempotent if the stale card is clicked again.
        if result is not None and result.handled and not result.ok and result.toast and chat_id:
            with contextlib.suppress(Exception):
                await self.send(
                    OutboundMessage(
                        channel=self.name,
                        chat_id=chat_id,
                        text=result.toast,
                        reply_to_id=message_id or None,
                    )
                )

    async def _settle_card(self, message_id: str, text: str) -> None:
        assert self._api is not None
        path = f"/open-apis/im/v1/messages/{quote(message_id)}"
        try:
            await self._api.request("PATCH", path, body={"content": card_content(text)})
        except Exception as e:  # noqa: BLE001 - the answer counted; the buttons stay
            log.warning("feishu: card %s could not be updated (%s)", message_id, e)

    async def _lookup(self, path: str, query: dict[str, str] | None = None) -> dict[str, Any]:
        """``data`` of a GET, or ``{}`` when the app may not read it."""
        assert self._api is not None
        try:
            return (await self._api.request("GET", path, query=query)).get("data") or {}
        except FeishuError as e:
            log.debug("feishu: %s refused (%s)", path, e)
            return {}

    async def _user_name(self, open_id: str) -> str:
        if not open_id or open_id in self._users:
            return self._users.get(open_id, "")
        data = await self._lookup(
            f"/open-apis/contact/v3/users/{quote(open_id)}", {"user_id_type": "open_id"}
        )
        return self._users.put(open_id, str((data.get("user") or {}).get("name") or ""))

    async def _chat_name(self, chat_id: str) -> str:
        if not chat_id or chat_id in self._chats:
            return self._chats.get(chat_id, "")
        data = await self._lookup(f"/open-apis/im/v1/chats/{quote(chat_id)}")
        return self._chats.put(chat_id, str(data.get("name") or ""))

    async def _message(self, message_id: str) -> tuple[str, tuple[InboundFile, ...]]:
        data = await self._lookup(f"/open-apis/im/v1/messages/{quote(message_id)}")
        items = data.get("items") or [{}]
        item = items[0]
        kind = str(item.get("msg_type") or "")
        content = str((item.get("body") or {}).get("content") or "")
        return (
            content_text(kind, content, item.get("mentions")),
            content_files(message_id, kind, content),
        )

    # -- sending -------------------------------------------------------------

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg``, its Markdown drawn; one with buttons as a card. What
        the platform does not take that way goes as plain text."""
        if self._api is None:
            raise RuntimeError("feishu: the channel is not running")
        mentions = [(oid, self._users.get(oid, "")) for oid in msg.mention_ids]
        kind, content = "post", post_content(msg.text, mentions)
        if msg.buttons:
            kind, content = "interactive", card_content(msg.text, msg.buttons)
        plain = ("text", text_content(msg.text, mentions))
        if len(content.encode()) > RICH_LIMIT:
            return await self._post(msg, *plain)
        try:
            sent = await self._post(msg, kind, content)
        except FeishuError as e:
            log.warning("feishu: %s refused (%s); sending text", kind, e)
            return await self._post(msg, *plain)
        if msg.buttons:
            self._cards.put(sent, (msg.text, _labels(msg.buttons)))
        return sent

    async def _post(self, msg: OutboundMessage, kind: str, content: str) -> str:
        """A reply (in its thread for a topic) when ``msg`` has a target, else
        into the chat. A refused reply (e.g. the target was withdrawn) is sent
        once more as a message of its own."""
        assert self._api is not None
        body: dict[str, Any] = {"msg_type": kind, "content": content}
        if target := msg.reply_to_id or msg.topic_id:
            path = f"/open-apis/im/v1/messages/{quote(target)}/reply"
            try:
                data = await self._api.request(
                    "POST", path, body={**body, "reply_in_thread": bool(msg.topic_id)}
                )
                return str(data["data"]["message_id"])
            except FeishuError as e:
                log.warning("feishu: reply refused (%s); sending into the chat", e)
        data = await self._api.request(
            "POST",
            "/open-apis/im/v1/messages",
            query={"receive_id_type": "chat_id"},
            body={**body, "receive_id": msg.chat_id},
        )
        return str(data["data"]["message_id"])


def _labels(buttons: Sequence[Sequence[tuple[str, str]]]) -> dict[str, str]:
    return {data: label for row in buttons for label, data in row}


def _callback_data(value: Any) -> str:
    """Normalize a card button value to the channel's opaque callback string."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{"):
            try:
                value = json.loads(text)
            except ValueError:
                return text
        else:
            return text
    if not isinstance(value, dict):
        return ""
    for key in ("data", "callback_data"):
        if isinstance(value.get(key), str):
            return value[key]
    ask_id = str(value.get("ask_id") or value.get("ask") or "")
    index = value.get("option_index", value.get("index"))
    if ask_id and isinstance(index, int) and not isinstance(index, bool):
        return f"ask:{ask_id}:{index}"
    return ""


async def _secret(host: Any, key: str) -> str:
    try:
        return await host.secret(key) or ""
    except KeyError:
        return ""
