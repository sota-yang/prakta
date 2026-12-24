"""Fakes for the Feishu bot channel: a channel host, an Open API that answers
from tables, an event source replaying handwritten payloads
(``events.json``) and a lark-cli runner."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta_plugin_feishu import FeishuChannel
from prakta_plugin_feishu.api import FeishuError

EVENTS: dict[str, dict[str, Any]] = json.loads((Path(__file__).parent / "events.json").read_text())


class FakeHost:
    def __init__(self) -> None:
        self.received: list[prakta_sdk.InboundMessage] = []
        self.callbacks: list[prakta_sdk.CallbackEvent] = []
        self.callback_result: prakta_sdk.CallbackResult | None = None
        self.inbound_failures = 0
        #: Whether a Bot answers what comes in.
        self.answers = True
        self.settings_by_channel: dict[str, dict[str, Any]] = {"feishu": {"owner_id": "ou_owner"}}
        self.secrets = {"feishu:FEISHU_APP_ID": "cli_test", "feishu:FEISHU_APP_SECRET": "s3cret"}

    async def inbound(self, msg: prakta_sdk.InboundMessage) -> bool:
        if self.inbound_failures:
            self.inbound_failures -= 1
            raise RuntimeError("host unavailable")
        self.received.append(msg)
        return self.answers

    async def callback(self, event: prakta_sdk.CallbackEvent) -> prakta_sdk.CallbackResult:
        self.callbacks.append(event)
        if self.callback_result is not None:
            return self.callback_result
        return prakta_sdk.CallbackResult(clear=event.data.startswith("ask:"))

    async def send(self, msg: prakta_sdk.OutboundMessage) -> str:
        raise AssertionError("the channel never sends through the host")

    async def settings(self, channel: str) -> dict[str, Any]:
        return self.settings_by_channel.get(channel, {})

    async def secret(self, key: str) -> str:
        return self.secrets[key]


def _item(
    msg_type: str, content: dict[str, Any], mentions: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """One message as ``GET /im/v1/messages/{id}`` returns it."""
    return {"msg_type": msg_type, "body": {"content": json.dumps(content)}, "mentions": mentions}


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str] | None, dict[str, Any] | None]] = []
        self.users = {"ou_owner": "Owner", "ou_lin": "User1", "ou_yi": "Yi"}
        self.chats = {"oc_duty": "Data on-call", "oc_review": "Tracking review"}
        self.messages = {
            "om_g_1": _item(
                "text",
                {"text": "@_user_1 今日新工单 3 个"},
                [{"key": "@_user_1", "id": "ou_bot", "id_type": "open_id", "name": "Prakta"}],
            ),
            "om_t_2": _item("text", {"text": "moved to Wednesday"}),
        }
        #: (method, path) -> the error the next such call raises.
        self.refuse: dict[tuple[str, str], FeishuError] = {}
        self.next_id = 900

    def paths(self, method: str | None = None) -> list[str]:
        return [path for m, path, _, _ in self.calls if method in (None, m)]

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.calls.append((method, path, query, body))
        if (method, path) in self.refuse:
            raise self.refuse.pop((method, path))
        parts = path.split("/")
        if path == "/open-apis/bot/v3/info":
            return {"code": 0, "msg": "ok", "bot": {"open_id": "ou_bot", "app_name": "Prakta"}}
        if path.startswith("/open-apis/contact/v3/users/"):
            name = self.users.get(parts[-1])
            if name is None:
                raise FeishuError(41050, "no user authority error")
            return {"code": 0, "data": {"user": {"open_id": parts[-1], "name": name}}}
        if path.startswith("/open-apis/im/v1/chats/"):
            return {"code": 0, "data": {"chat_id": parts[-1], "name": self.chats[parts[-1]]}}
        if method == "GET" and path.startswith("/open-apis/im/v1/messages/"):
            return {"code": 0, "data": {"items": [self.messages[parts[-1]]]}}
        if path.endswith("/reactions"):
            return {"code": 0, "data": {"reaction_id": "r_1"}}
        if method == "PATCH":
            return {"code": 0, "data": {}}
        if method == "POST":
            self.next_id += 1
            return {"code": 0, "msg": "success", "data": {"message_id": f"om_sent_{self.next_id}"}}
        raise AssertionError(f"unexpected call {method} {path}")

    async def download(self, path: str, *, query: dict[str, str]) -> bytes:
        self.calls.append(("GET", path, query, None))
        return b"content"

    def sent(self) -> list[tuple[str, dict[str, Any] | None, dict[str, Any]]]:
        """The messages posted: ``(path, query, body)``."""
        return [
            (path, query, body or {})
            for method, path, query, body in self.calls
            if method == "POST" and not path.endswith("/reactions")
        ]


class FakeEvents:
    """Replays payloads, then returns as if ``stop`` were set."""

    def __init__(self, *names: str) -> None:
        self.names = names

    async def run(self, on_event: Any, stop: asyncio.Event) -> None:
        for name in self.names:
            await on_event(EVENTS[name])


class FakeLarkCli:
    def __init__(self) -> None:
        self.missing = False
        self.calls: list[tuple[list[str], str]] = []

    async def __call__(self, argv: list[str], stdin: str) -> tuple[int, str, str]:
        self.calls.append((argv, stdin))
        return (127, "", "not found") if self.missing else (0, "", "")


class Harness:
    events = EVENTS

    def __init__(self, host: FakeHost, data_dir: Path) -> None:
        self.host = host
        self.data_dir = data_dir
        self.api = FakeApi()
        self.lark_cli = FakeLarkCli()

    def channel(self, *names: str) -> FeishuChannel:
        return FeishuChannel(
            data_dir=self.data_dir,
            api=self.api,
            events=FakeEvents(*names),
            run_command=self.lark_cli,
        )

    async def run(self, *names: str) -> FeishuChannel:
        """Run a channel over the named payloads; the given API stays usable
        for sends afterwards."""
        channel = self.channel(*names)
        await asyncio.wait_for(channel.run(asyncio.Event()), 5)
        return channel

    async def receive(self, *names: str) -> list[prakta_sdk.InboundMessage]:
        await self.run(*names)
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
def fs(host: FakeHost, tmp_path: Path) -> Harness:
    return Harness(host, tmp_path)


class FakeSecrets:
    """A plugin's secrets; what is not given is unset."""

    def __init__(self, **values: str) -> None:
        self.values = values

    async def get(self, key: str) -> str:
        return self.values.get(key, "")

    async def require(self, key: str) -> str:
        return self.values[key]


@pytest.fixture
def plugin_context() -> Any:
    def make(settings: dict[str, Any] | None = None, **secrets: str) -> prakta_sdk.PluginContext:
        return prakta_sdk.PluginContext(
            name="feishu", settings=settings or {}, secrets=FakeSecrets(**secrets)
        )

    return make
