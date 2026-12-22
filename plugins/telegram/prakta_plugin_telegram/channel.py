"""The Telegram bot channel: long-polls ``getUpdates`` and sends with ``sendMessage``."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

import prakta_sdk
from prakta_sdk import Channel, InboundMessage, OutboundMessage

from .bot_api import BotApi, HttpBotApi, TelegramError
from .mapping import CHANNEL, TEXT_LIMIT, Bot, split_text, to_inbound, utf16_len

log = logging.getLogger("prakta_plugin_telegram")

TOKEN_SECRET = "TELEGRAM_BOT_TOKEN"
#: Seconds a ``getUpdates`` call waits for news.
POLL_TIMEOUT = 25
#: Messages the host could not take that are kept for a retry; older ones
#: are dropped (the plugin never keeps chat history).
PENDING_CAP = 20
_NAMES_CAP = 500


def _default_data_dir(name: str) -> Path:
    root = os.environ.get("PRAKTA_DATA_DIR") or "~/.prakta/data"
    return Path(root).expanduser() / "plugin-data" / name


class TelegramChannel(Channel):
    """A Telegram bot in groups and DMs.

    ``data_dir`` is the plugin's private directory (``plugin-data/<name>``);
    it holds only the poll offset and the few messages the host has not
    taken yet. ``api`` replaces the Bot API client (tests).
    """

    name = CHANNEL
    supports_reply_to = True
    supports_mentions = True
    owner_account = False

    def __init__(self, *, data_dir: str | os.PathLike[str] | None = None, api: Any = None):
        self._data_dir = Path(data_dir) if data_dir else _default_data_dir(self.name)
        self._given_api: BotApi | None = api
        self._api: BotApi | None = api
        self._bot: Bot | None = None
        self._owner_id = ""
        #: user id -> how to show them in a mention, from messages seen.
        self._names: OrderedDict[str, str] = OrderedDict()

    @property
    def _state_path(self) -> Path:
        return self._data_dir / "state.json"

    # -- receiving -----------------------------------------------------------

    async def run(self, stop: Any) -> None:
        host = prakta_sdk.get_host()
        token = await _secret(host, f"{self.name}:{TOKEN_SECRET}")
        if not token and self._given_api is None:
            log.warning("telegram: %s is not set; the channel stays idle", TOKEN_SECRET)
            await stop.wait()
            return
        settings = await host.settings(self.name)
        self._owner_id = str(settings.get("owner_user_id") or "").strip()
        api = self._api = self._given_api or HttpBotApi(token)
        try:
            me = await api.call("getMe", {})
            self._bot = Bot(id=str(me["id"]), username=str(me.get("username") or ""))
            state = self._load_state()
            backoff = 1.0
            while not stop.is_set():
                await self._retry_pending(state)
                try:
                    updates = await _until_stopped(
                        api.call(
                            "getUpdates",
                            {
                                "offset": state["offset"],
                                "timeout": POLL_TIMEOUT,
                                "allowed_updates": ["message", "callback_query"],
                            },
                            timeout=POLL_TIMEOUT + 10,
                        ),
                        stop,
                    )
                except TelegramError as e:
                    wait = e.retry_after or (10.0 if e.code == 409 else backoff)
                    log.warning("telegram: getUpdates refused (%s); retrying in %ss", e, wait)
                    await _sleep(wait, stop)
                    backoff = min(backoff * 2, 60.0)
                    continue
                except httpx.HTTPError as e:
                    log.warning("telegram: getUpdates failed (%s); retrying in %ss", e, backoff)
                    await _sleep(backoff, stop)
                    backoff = min(backoff * 2, 60.0)
                    continue
                if updates is None:
                    break
                backoff = 1.0
                for update in updates:
                    state["offset"] = int(update["update_id"]) + 1
                    message = update.get("message")
                    if message:
                        await self._push(message, state)
                    callback = update.get("callback_query")
                    if callback:
                        await self._handle_callback(callback)
                if updates:
                    self._save_state(state)
        finally:
            self._api = self._given_api
            if self._given_api is None:
                await api.aclose()

    async def _push(self, message: dict[str, Any], state: dict[str, Any]) -> None:
        assert self._bot is not None
        try:
            msg = to_inbound(message, bot=self._bot, owner_id=self._owner_id)
        except (KeyError, TypeError, ValueError):
            log.exception("telegram: skipped a message that could not be read")
            return
        if msg is None:
            return
        self._remember(msg.sender_id, message.get("from") or {})
        try:
            await prakta_sdk.inbound(msg)
        except Exception:
            log.exception("telegram: the host did not take message %s", msg.message_id)
            state["pending"] = [*state["pending"], asdict(msg)][-PENDING_CAP:]

    async def _handle_callback(self, callback: dict[str, Any]) -> None:
        """Answer an inline-button press and clear it only after settlement."""
        api = self._api
        cid = str(callback.get("id") or "")
        data = str(callback.get("data") or "")
        sender = callback.get("from") or {}
        message = callback.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id") or "")
        message_id = str(message.get("message_id") or "")
        topic_id = str(message.get("message_thread_id") or "")
        sender_id = str(sender.get("id") or "")
        chat_type = str(chat.get("type") or "")
        chat_kind = (
            "group"
            if chat_type in ("group", "supergroup")
            else "dm"
            if chat_type == "private"
            else ""
        )
        result: prakta_sdk.CallbackResult | None = None
        if data:
            try:
                result = await prakta_sdk.callback(
                    prakta_sdk.CallbackEvent(
                        data=data,
                        channel=self.name,
                        chat_id=chat_id,
                        user_id=sender_id,
                        message_id=message_id,
                        is_owner=bool(
                            self._owner_id
                            and sender_id == self._owner_id
                            and not callback.get("sender_chat")
                        ),
                        chat_kind=chat_kind,
                        topic_id=topic_id,
                    )
                )
            except Exception:
                log.exception("telegram: the host did not take callback %s", data)
        if api is not None and cid:
            params: dict[str, Any] = {"callback_query_id": cid}
            if result is not None and result.toast:
                params["text"] = result.toast[:200]
                params["show_alert"] = not result.ok
            with contextlib.suppress(Exception):
                await api.call("answerCallbackQuery", params)
        # Removing the keyboard on a failed dispatch would hide the retry path
        # while the ask has already been reopened. Older hosts return None;
        # for their ask callbacks preserve the historical clear behavior.
        clear = result.clear if result is not None else data.startswith("ask:")
        if clear and api is not None and chat_id and message_id:
            with contextlib.suppress(Exception):
                await api.call(
                    "editMessageReplyMarkup",
                    {
                        "chat_id": chat_id,
                        "message_id": int(message_id),
                        "reply_markup": {"inline_keyboard": []},
                    },
                )

    async def _retry_pending(self, state: dict[str, Any]) -> None:
        if not state["pending"]:
            return
        left = []
        for item in state["pending"]:
            try:
                await prakta_sdk.inbound(InboundMessage(**item))
            except Exception:
                log.warning("telegram: message %s still waiting", item["message_id"], exc_info=True)
                left.append(item)
        if len(left) != len(state["pending"]):
            state["pending"] = left
            self._save_state(state)

    def _remember(self, user_id: str, user: dict[str, Any]) -> None:
        if not user_id or not user:
            return
        shown = f"@{user['username']}" if user.get("username") else user.get("first_name")
        if shown:
            self._names[user_id] = str(shown)
            self._names.move_to_end(user_id)
            while len(self._names) > _NAMES_CAP:
                self._names.popitem(last=False)

    def _load_state(self) -> dict[str, Any]:
        try:
            data = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            data = {}
        return {"offset": int(data.get("offset") or 0), "pending": list(data.get("pending") or [])}

    def _save_state(self, state: dict[str, Any]) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False))
        with contextlib.suppress(OSError):
            tmp.chmod(0o600)
        tmp.replace(self._state_path)
        with contextlib.suppress(OSError):
            self._state_path.chmod(0o600)

    # -- sending -------------------------------------------------------------

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg``; a long text goes out in several messages and the
        first one's id is returned. When Telegram refuses the reply, topic or
        mentions, the text is sent once more as a plain message."""
        api = self._api
        if api is None:
            raise RuntimeError("telegram: the channel is not running")
        prefix, entities = self._mention_prefix(msg.mention_ids)
        chunks = split_text(msg.text, TEXT_LIMIT - len(prefix))
        first_id = ""
        for index, chunk in enumerate(chunks):
            params: dict[str, Any] = {"chat_id": msg.chat_id, "text": chunk}
            if msg.topic_id:
                params["message_thread_id"] = int(msg.topic_id)
            if index == 0:
                params["text"] = prefix + chunk
                if entities:
                    params["entities"] = entities
                if msg.buttons:
                    params["reply_markup"] = {
                        "inline_keyboard": [
                            [{"text": label, "callback_data": data[:64]} for label, data in row]
                            for row in msg.buttons
                        ]
                    }
                if msg.reply_to_id:
                    params["reply_parameters"] = {
                        "message_id": int(msg.reply_to_id),
                        "allow_sending_without_reply": True,
                    }
            try:
                sent = await api.call("sendMessage", params)
            except TelegramError as e:
                if e.code != 400 or set(params) == {"chat_id", "text"}:
                    raise
                log.warning("telegram: send refused (%s); sending plain", e)
                plain = {"chat_id": msg.chat_id, "text": params["text"]}
                sent = await api.call("sendMessage", plain)
            first_id = first_id or str(sent["message_id"])
        return first_id

    def _mention_prefix(self, user_ids: tuple[str, ...]) -> tuple[str, list[dict[str, Any]]]:
        prefix, entities = "", []
        for user_id in user_ids:
            shown = self._names.get(user_id, "user")
            entities.append(
                {
                    "type": "text_mention",
                    "offset": utf16_len(prefix),
                    "length": utf16_len(shown),
                    "user": {"id": int(user_id), "is_bot": False, "first_name": shown},
                }
            )
            prefix += f"{shown} "
        return prefix, entities


async def _secret(host: Any, key: str) -> str:
    try:
        return await host.secret(key) or ""
    except KeyError:
        return ""


async def _until_stopped(call: Any, stop: asyncio.Event) -> Any:
    """``await call`` unless ``stop`` is set first (then ``None``)."""
    task = asyncio.ensure_future(call)
    stopped = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({task, stopped}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stopped.cancel()
    if not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return None
    return task.result()


async def _sleep(seconds: float, stop: asyncio.Event) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)
