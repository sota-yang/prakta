"""The Feishu / Lark bot channel: long-connection events in, Open API sends out."""

from __future__ import annotations

import contextlib
import json
import logging
import os
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

import prakta_sdk
from prakta_sdk import Channel, OutboundMessage

from . import lark_cli
from .api import FeishuApi, FeishuError, LarkApi
from .events import CARD_ACTION_EVENT, MESSAGE_EVENT, EventSource, LongConnection
from .mapping import CHANNEL, content_text, reply_target, sender_ids, text_content, to_inbound

log = logging.getLogger("prakta_plugin_feishu")

APP_ID_SECRET = "FEISHU_APP_ID"
APP_SECRET_SECRET = "FEISHU_APP_SECRET"
#: The lark-cli profile the history skill names.
LARK_CLI_PROFILE = "prakta-feishu"
_CACHE_CAP = 1000
_PENDING_CAP = 20


class _Cache(OrderedDict[str, str]):
    def put(self, key: str, value: str) -> str:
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
        self._users = _Cache()
        self._chats = _Cache()

    # -- receiving -----------------------------------------------------------

    async def run(self, stop: Any) -> None:
        host = prakta_sdk.get_host()
        app_id = await _secret(host, f"{self.name}:{APP_ID_SECRET}")
        app_secret = await _secret(host, f"{self.name}:{APP_SECRET_SECRET}")
        if not (app_id and app_secret) and self._given_api is None:
            log.warning(
                "feishu: %s / %s are not set; the channel stays idle",
                APP_ID_SECRET,
                APP_SECRET_SECRET,
            )
            await stop.wait()
            return
        settings = await host.settings(self.name)
        self._owner_id = str(settings.get("owner_id") or "").strip()
        domain = str(settings.get("domain") or "feishu")
        api = self._given_api or LarkApi(app_id, app_secret, domain=domain)
        events = self._given_events or LongConnection(app_id, app_secret, domain=domain)
        info = await api.request("GET", "/open-apis/bot/v3/info")
        self._bot_open_id = str((info.get("bot") or {}).get("open_id") or "")
        if app_id and app_secret:
            await lark_cli.ensure_profile(
                LARK_CLI_PROFILE, app_id, app_secret, brand=domain, run=self._run_command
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
                await prakta_sdk.inbound(prakta_sdk.InboundMessage(**item))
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
            msg = to_inbound(
                event,
                bot_open_id=self._bot_open_id,
                owner_id=self._owner_id,
                chat_title=""
                if message.get("chat_type") == "p2p"
                else await self._chat_name(str(message.get("chat_id") or "")),
                sender_name=await self._user_name(sender),
                quoted_text=await self._message_text(reply_to) if reply_to else "",
            )
        except Exception:
            log.exception("feishu: skipped message %s", message.get("message_id"))
            return
        if msg is None:
            return
        try:
            await prakta_sdk.inbound(msg)
        except Exception:
            log.exception("feishu: the host did not take message %s", msg.message_id)
            # Persist before returning from the event handler. The WebSocket
            # dispatcher currently acks independently, so this is local crash
            # recovery, not a provider replay/ack guarantee.
            self._pending = [*self._pending, asdict(msg)][-_PENDING_CAP:]
            with contextlib.suppress(OSError):
                self._save_pending()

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

    async def _message_text(self, message_id: str) -> str:
        data = await self._lookup(f"/open-apis/im/v1/messages/{quote(message_id)}")
        items = data.get("items") or [{}]
        item = items[0]
        body = item.get("body") or {}
        return content_text(
            str(item.get("msg_type") or ""), str(body.get("content") or ""), item.get("mentions")
        )

    # -- sending -------------------------------------------------------------

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg`` as text: a reply (in its thread for a topic) when it
        has a target, else into the chat. A refused reply (e.g. the target
        was withdrawn) is sent once more as a plain message."""
        api = self._api
        if api is None:
            raise RuntimeError("feishu: the channel is not running")
        mentions = [(oid, self._users.get(oid, "")) for oid in msg.mention_ids]
        content = text_content(msg.text, mentions)
        target = msg.reply_to_id or msg.topic_id
        if target:
            try:
                data = await api.request(
                    "POST",
                    f"/open-apis/im/v1/messages/{quote(target)}/reply",
                    body={
                        "msg_type": "text",
                        "content": content,
                        "reply_in_thread": bool(msg.topic_id),
                    },
                )
                return str(data["data"]["message_id"])
            except FeishuError as e:
                log.warning("feishu: reply refused (%s); sending plain", e)
        data = await api.request(
            "POST",
            "/open-apis/im/v1/messages",
            query={"receive_id_type": "chat_id"},
            body={"receive_id": msg.chat_id, "msg_type": "text", "content": content},
        )
        return str(data["data"]["message_id"])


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
