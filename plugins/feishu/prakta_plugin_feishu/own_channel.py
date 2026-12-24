# ruff: noqa: RUF001
"""The owner's own Feishu / Lark identity as a channel, by polling.

Feishu pushes events only to apps (bots), never for a user identity, so the
owner's recently active chats are polled with the owner's login. Each chat
keeps a cursor (the newest message time seen and the ids at that time) in
the plugin data dir; no message is stored.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import prakta_sdk
from prakta_sdk import Channel, OutboundMessage

from .api import FeishuError
from .content import text_content
from .lark_cli import LarkCliApi, OpenApi, RateLimited, SignedOut, command_of, own_profile
from .mapping import OWN_CHANNEL, item_inbound, item_sender, item_text, reply_target

log = logging.getLogger("prakta_plugin_feishu")

DEFAULT_POLL_SECONDS = 20.0
DEFAULT_MAX_CHATS = 20
#: Polls between two refreshes of the recently active chat list.
CHAT_REFRESH_EVERY = 6
#: Pages of new messages read from one chat in one poll.
MAX_PAGES = 5
#: Chats whose cursor is kept after they drop out of the active list.
KNOWN_CHATS_CAP = 200
RATE_LIMIT_PAUSE = 60.0
MAX_BACKOFF = 600.0
LOGIN_RETRY_SECONDS = 30.0


def _default_data_dir(name: str) -> Path:
    root = os.environ.get("PRAKTA_DATA_DIR") or "~/.prakta/data"
    return Path(root).expanduser() / "plugin-data" / name


async def _as_owner(settings: Mapping[str, Any]) -> OpenApi:
    profile = await own_profile(settings)
    if profile is None:
        raise SignedOut(-1, "no login", expired=False)
    return LarkCliApi(command=command_of(settings), profile=profile)


class FeishuOwnChannel(Channel):
    """The owner's Feishu chats, polled through ``lark-cli`` as the owner.

    ``data_dir`` holds the per-chat cursors. ``api`` replaces the lark-cli
    client and ``clock`` the wall clock (tests).
    """

    name = OWN_CHANNEL
    title = "飞书（本人账号）"
    supports_reply_to = True
    supports_mentions = True
    owner_account = True

    def __init__(
        self,
        *,
        data_dir: str | os.PathLike[str] | None = None,
        api: OpenApi | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir else _default_data_dir(self.name)
        self._given_api = api
        self._api: OpenApi | None = api
        self._clock = clock
        self._me = ""
        self._names: dict[str, str] = {}

    @property
    def _state_path(self) -> Path:
        return self._data_dir / "state.json"

    async def wanted(self, ctx: prakta_sdk.PluginContext) -> bool:
        return bool(ctx.settings.get("own_channel"))

    # -- receiving -----------------------------------------------------------

    async def run(self, stop: Any) -> None:
        settings = await prakta_sdk.get_host().settings(self.name)
        interval = float(settings.get("poll_seconds") or DEFAULT_POLL_SECONDS)
        max_chats = int(settings.get("max_chats") or DEFAULT_MAX_CHATS)
        api = await self._login(settings, stop)
        if api is None:
            return
        self._api = api
        state = self._load_state()
        wait, polls = interval, 0
        try:
            while not stop.is_set():
                try:
                    if polls % CHAT_REFRESH_EVERY == 0:
                        await self._refresh_chats(api, state, max_chats, stop)
                    for chat_id in state["active"]:
                        if stop.is_set():
                            break
                        await self._poll_chat(api, state, chat_id, stop)
                    wait = interval
                except RateLimited as e:
                    wait = min(max(wait * 2, RATE_LIMIT_PAUSE), MAX_BACKOFF)
                    log.warning("feishu_own: rate limited (%s); next poll in %ss", e, wait)
                except FeishuError as e:
                    log.warning("feishu_own: poll failed (%s)", e)
                polls += 1
                self._save_state(state)
                await _sleep(wait, stop)
        finally:
            self._api = self._given_api

    async def _login(self, settings: Mapping[str, Any], stop: asyncio.Event) -> OpenApi | None:
        """Learn who the owner is; until lark-cli is logged in, retry."""
        told = ""
        while not stop.is_set():
            try:
                api = self._given_api or await _as_owner(settings)
                me = await api.request("GET", "/open-apis/authen/v1/user_info")
            except (FeishuError, RuntimeError) as e:
                if str(e) != told:
                    told = str(e)
                    log.warning("feishu_own: the owner is not signed in (%s)", e)
                await _sleep(LOGIN_RETRY_SECONDS, stop)
                continue
            self._me = str(me.get("open_id") or "")
            self._names[self._me] = str(me.get("name") or "")
            return api
        return None

    async def _refresh_chats(
        self, api: OpenApi, state: dict[str, Any], max_chats: int, stop: asyncio.Event
    ) -> None:
        """The most recently active chats become the polled ones. A chat
        seen for the first time starts at the previous refresh, so the
        messages that made it active are not missed."""
        now = int(self._clock() * 1000)
        data = await api.request(
            "GET",
            "/open-apis/im/v1/chats",
            query={
                "types": "p2p,group",
                "sort_type": "ByActiveTimeDesc",
                "page_size": str(min(max_chats, 100)),
            },
        )
        since = int(state.get("since") or now)
        active = []
        for item in (data.get("items") or [])[:max_chats]:
            if stop.is_set():
                # Shutdown mid-refresh: keep the previous active list and
                # cursors; the next run rebuilds it.
                return
            chat_id = str(item.get("chat_id") or "")
            if not chat_id:
                continue
            if chat_id not in state["chats"]:
                info = await self._lookup(api, f"/open-apis/im/v1/chats/{quote(chat_id)}")
                mode = info.get("chat_mode") or item.get("chat_mode") or item.get("chat_type")
                state["chats"][chat_id] = {
                    "cursor": since,
                    "seen": [],
                    "title": str(info.get("name") or item.get("name") or ""),
                    "kind": "dm" if mode == "p2p" else "group",
                }
            active.append(chat_id)
        state["active"] = active
        state["since"] = now
        for chat_id in [c for c in state["chats"] if c not in active][
            : max(0, len(state["chats"]) - KNOWN_CHATS_CAP)
        ]:
            del state["chats"][chat_id]

    async def _poll_chat(
        self, api: OpenApi, state: dict[str, Any], chat_id: str, stop: asyncio.Event
    ) -> None:
        info = state["chats"][chat_id]
        # Fixed for the whole page sequence: the page token belongs to it.
        start = str(int(info["cursor"]) // 1000)
        page_token = ""
        for _ in range(MAX_PAGES):
            if stop.is_set():
                return
            query = {
                "container_id_type": "chat",
                "container_id": chat_id,
                "start_time": start,
                "sort_type": "ByCreateTimeAsc",
                "page_size": "50",
            }
            if page_token:
                query["page_token"] = page_token
            data = await api.request("GET", "/open-apis/im/v1/messages", query=query)
            for item in data.get("items") or ():
                if stop.is_set():
                    return
                created, message_id = int(item.get("create_time") or 0), item.get("message_id")
                if created < info["cursor"] or message_id in info["seen"]:
                    continue
                await self._push(api, item, info)
                if created > info["cursor"]:
                    info["cursor"], info["seen"] = created, []
                info["seen"].append(message_id)
            page_token = str(data.get("page_token") or "")
            if not data.get("has_more") or not page_token:
                return

    async def _push(self, api: OpenApi, item: dict[str, Any], chat: dict[str, Any]) -> None:
        try:
            reply_to, _ = reply_target(item)
            msg = item_inbound(
                item,
                me=self._me,
                chat_title=chat["title"],
                chat_kind=chat["kind"],
                sender_name=await self._user_name(api, item_sender(item)),
                quoted_text=await self._message_text(api, reply_to) if reply_to else "",
            )
        except (KeyError, TypeError, ValueError):
            log.exception("feishu_own: skipped message %s", item.get("message_id"))
            return
        if msg is None:
            return
        try:
            await prakta_sdk.inbound(msg)
        except Exception:
            log.exception("feishu_own: the host did not take message %s", msg.message_id)

    async def _lookup(self, api: OpenApi, path: str, query: dict[str, Any] | None = None) -> dict:
        try:
            return await api.request("GET", path, query=query)
        except RateLimited:
            raise
        except FeishuError as e:
            log.debug("feishu_own: %s refused (%s)", path, e)
            return {}

    async def _user_name(self, api: OpenApi, open_id: str) -> str:
        if not open_id or open_id in self._names:
            return self._names.get(open_id, "")
        data = await self._lookup(
            api, f"/open-apis/contact/v3/users/{quote(open_id)}", {"user_id_type": "open_id"}
        )
        self._names[open_id] = name = str((data.get("user") or {}).get("name") or "")
        return name

    async def _message_text(self, api: OpenApi, message_id: str) -> str:
        data = await self._lookup(api, f"/open-apis/im/v1/messages/{quote(message_id)}")
        items = data.get("items") or []
        return item_text(items[0]) if items else ""

    def _load_state(self) -> dict[str, Any]:
        try:
            data = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            data = {}
        return {
            "since": data.get("since"),
            "chats": dict(data.get("chats") or {}),
            "active": list(data.get("active") or []),
        }

    def _save_state(self, state: dict[str, Any]) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False))
        tmp.replace(self._state_path)

    # -- sending -------------------------------------------------------------

    async def send(self, msg: OutboundMessage) -> str:
        """Post ``msg`` as the owner: a reply (in its thread for a topic)
        when it has a target, else into the chat. A refused reply is sent
        once more as a plain message."""
        api = self._api
        if api is None:
            raise RuntimeError("feishu_own: the channel is not running")
        mentions = [(oid, self._names.get(oid, "")) for oid in msg.mention_ids]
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
                return str(data["message_id"])
            except RateLimited:
                raise
            except FeishuError as e:
                log.warning("feishu_own: reply refused (%s); sending plain", e)
        data = await api.request(
            "POST",
            "/open-apis/im/v1/messages",
            query={"receive_id_type": "chat_id"},
            body={"receive_id": msg.chat_id, "msg_type": "text", "content": content},
        )
        return str(data["message_id"])


async def _sleep(seconds: float, stop: asyncio.Event) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)
