"""Fakes for the Feishu own-account channel: a channel host, a clock and an
Open API (what lark-cli returns as ``data``) holding handwritten chats and
message items."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta_plugin_feishu import FeishuOwnChannel
from prakta_plugin_feishu.api import FeishuError

#: The fake clock's start, in seconds; messages are placed around it.
T0 = 1797472800


def item(
    message_id: str,
    chat_id: str,
    sender: str,
    text: str = "",
    *,
    at: float = 1,
    msg_type: str = "text",
    content: dict[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """A message item as ``GET /open-apis/im/v1/messages`` lists it; ``at``
    is seconds after :data:`T0`."""
    return {
        "message_id": message_id,
        "chat_id": chat_id,
        "msg_type": msg_type,
        "create_time": str(int((T0 + at) * 1000)),
        "update_time": str(int((T0 + at) * 1000)),
        "deleted": False,
        "updated": False,
        "sender": {"id": sender, "id_type": "open_id", "sender_type": "user", "tenant_key": "t"},
        "body": {"content": json.dumps(content if content is not None else {"text": text})},
        **fields,
    }


MENTION_OWNER = [{"key": "@_user_1", "id": "ou_owner", "id_type": "open_id", "name": "Owner"}]


def default_messages() -> dict[str, list[dict[str, Any]]]:
    return {
        "oc_p2p_jia": [
            item("om_old", "oc_p2p_jia", "ou_jia", "before Prakta started", at=-60),
            item("om_1", "oc_p2p_jia", "ou_jia", "can you join the review tomorrow", at=1),
            item("om_2", "oc_p2p_jia", "ou_owner", "/ai check my calendar", at=2),
        ],
        "oc_review": [
            item(
                "om_3",
                "oc_review",
                "ou_yi",
                "@_user_1 moved to Wednesday",
                at=3,
                mentions=MENTION_OWNER,
            ),
            item("om_4", "oc_review", "ou_jia", "ok", at=4, parent_id="om_3", root_id="om_3"),
            item(
                "om_5",
                "oc_review",
                "ou_jia",
                "in the topic",
                at=5,
                parent_id="om_3",
                root_id="om_3",
                thread_id="omt_3",
            ),
            item("om_6", "oc_review", "ou_jia", at=6, msg_type="image", content={"image_key": "k"}),
            item("om_7", "oc_review", "ou_jia", "gone", at=7, deleted=True),
            item("om_8", "oc_review", "ou_jia", at=8, msg_type="system", content={}),
        ],
    }


class FakeHost:
    def __init__(self) -> None:
        self.received: list[prakta_sdk.InboundMessage] = []
        self.callbacks: list[prakta_sdk.CallbackEvent] = []
        self.stored_settings: dict[str, Any] = {"poll_seconds": 0.001}

    async def inbound(self, msg: prakta_sdk.InboundMessage) -> bool:
        self.received.append(msg)
        return True

    async def callback(self, event: prakta_sdk.CallbackEvent) -> prakta_sdk.CallbackResult:
        self.callbacks.append(event)
        return prakta_sdk.CallbackResult()

    async def send(self, msg: prakta_sdk.OutboundMessage) -> str:
        raise AssertionError("the channel never sends through the host")

    async def settings(self, channel: str) -> dict[str, Any]:
        return self.stored_settings

    async def secret(self, key: str) -> str:
        raise KeyError(key)


class FakeApi:
    def __init__(self) -> None:
        self.chats = [
            {"chat_id": "oc_p2p_jia", "chat_mode": "p2p", "name": ""},
            {"chat_id": "oc_review", "chat_mode": "group", "name": "Tracking review"},
        ]
        self.messages = default_messages()
        self.users = {"ou_owner": "Owner", "ou_jia": "Jia", "ou_yi": "Yi"}
        self.calls: list[tuple[str, str, dict[str, Any] | None, dict[str, Any] | None]] = []
        self.page_size = 50
        self.logged_in = True
        #: errors raised by the next calls to a path, in order.
        self.errors: dict[str, list[FeishuError]] = {}
        self.next_id = 900

    def count(self, path: str) -> int:
        return sum(1 for _, p, _, _ in self.calls if p == path)

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.calls.append((method, path, query, body))
        if self.errors.get(path):
            raise self.errors[path].pop(0)
        query = query or {}
        if path == "/open-apis/authen/v1/user_info":
            if not self.logged_in:
                raise FeishuError(99991677, "user access token expired")
            return {"open_id": "ou_owner", "name": "Owner"}
        if path == "/open-apis/im/v1/chats":
            return {"items": [{"chat_id": c["chat_id"]} for c in self.chats], "has_more": False}
        if path.startswith("/open-apis/im/v1/chats/"):
            return next(c for c in self.chats if c["chat_id"] == path.rsplit("/", 1)[1])
        if path.startswith("/open-apis/contact/v3/users/"):
            name = self.users.get(path.rsplit("/", 1)[1])
            if name is None:
                raise FeishuError(41050, "no user authority error")
            return {"user": {"name": name}}
        if method == "GET" and path == "/open-apis/im/v1/messages":
            start = int(query["start_time"]) * 1000
            found = [
                m
                for m in self.messages.get(query["container_id"], [])
                if int(m["create_time"]) >= start
            ]
            found.sort(key=lambda m: int(m["create_time"]))
            offset = int(query.get("page_token") or 0)
            page = found[offset : offset + self.page_size]
            more = offset + self.page_size < len(found)
            return {
                "items": page,
                "has_more": more,
                "page_token": str(offset + self.page_size) if more else "",
            }
        if method == "GET" and path.startswith("/open-apis/im/v1/messages/"):
            wanted = path.rsplit("/", 1)[1]
            found = [m for ms in self.messages.values() for m in ms if m["message_id"] == wanted]
            return {"items": found}
        if method == "POST":
            self.next_id += 1
            return {"message_id": f"om_sent_{self.next_id}"}
        raise AssertionError(f"unexpected call {method} {path}")


class Harness:
    def __init__(self, host: FakeHost, data_dir: Path) -> None:
        self.host = host
        self.data_dir = data_dir
        self.api = FakeApi()
        self.now = float(T0)

    def channel(self) -> FeishuOwnChannel:
        return FeishuOwnChannel(data_dir=self.data_dir, api=self.api, clock=lambda: self.now)

    async def run(self, until: Callable[[FakeApi], bool] | None = None) -> FeishuOwnChannel:
        """Run a channel until ``until`` holds (by default: every chat
        polled once); the given API stays usable for sends afterwards."""
        polls = self.api.count("/open-apis/im/v1/messages") + len(self.api.chats)
        done = until or (lambda api: api.count("/open-apis/im/v1/messages") >= polls)
        channel = self.channel()
        stop = asyncio.Event()
        task = asyncio.create_task(channel.run(stop))
        async with asyncio.timeout(5):
            while not done(self.api) and not task.done():
                await asyncio.sleep(0.001)
        stop.set()
        await asyncio.wait_for(task, 5)
        return channel

    def state(self) -> dict[str, Any]:
        return json.loads((self.data_dir / "state.json").read_text())

    def by_id(self) -> dict[str, prakta_sdk.InboundMessage]:
        return {m.message_id: m for m in self.host.received}


@pytest.fixture
def host() -> Iterator[FakeHost]:
    fake = FakeHost()
    prakta_sdk.set_host(fake)
    yield fake
    prakta_sdk.set_host(None)


@pytest.fixture
def own(host: FakeHost, tmp_path: Path) -> Harness:
    return Harness(host, tmp_path / "plugin-data" / "feishu_own")


@pytest.fixture
def make_item() -> Callable[..., dict[str, Any]]:
    return item
