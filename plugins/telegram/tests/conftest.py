"""Fakes for the Telegram channel: a channel host and a Bot API that serves
handwritten updates (``messages.json``) and records every call."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta_plugin_telegram import TelegramChannel

MESSAGES: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).parent / "messages.json").read_text()
)
BOT_ID = 42
OWNER_ID = 1001


class FakeHost:
    def __init__(self) -> None:
        self.received: list[prakta_sdk.InboundMessage] = []
        self.callbacks: list[prakta_sdk.CallbackEvent] = []
        self.callback_result: prakta_sdk.CallbackResult | None = None
        self.settings_by_channel: dict[str, dict[str, Any]] = {
            "telegram": {"owner_user_id": str(OWNER_ID)}
        }
        self.secrets: dict[str, str] = {"telegram:TELEGRAM_BOT_TOKEN": "123:abc"}
        #: inbound calls that fail before the host takes messages again.
        self.failures = 0

    async def inbound(self, msg: prakta_sdk.InboundMessage) -> bool:
        if self.failures:
            self.failures -= 1
            raise RuntimeError("host unavailable")
        self.received.append(msg)
        return True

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


class FakeBotApi:
    """Serves ``batches`` of updates, then sets ``stop`` and long-polls forever."""

    def __init__(self, batches: list[Any] | None = None) -> None:
        self.batches = list(batches or [])
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.stop = asyncio.Event()
        self.send_errors: list[Exception] = []
        self.next_id = 900

    def method_calls(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.calls if name == method]

    async def call(self, method: str, params: dict[str, Any], *, timeout: float | None = None):
        self.calls.append((method, params))
        if method == "getMe":
            return {"id": BOT_ID, "is_bot": True, "first_name": "Prakta", "username": "prakta_bot"}
        if method == "getUpdates":
            if self.batches:
                batch = self.batches.pop(0)
                if isinstance(batch, Exception):
                    raise batch
                return batch
            self.stop.set()
            await asyncio.sleep(3600)
        if method == "sendMessage":
            if self.send_errors:
                raise self.send_errors.pop(0)
            self.next_id += 1
            return {"message_id": self.next_id, "chat": {"id": params["chat_id"]}}
        if method in ("answerCallbackQuery", "editMessageReplyMarkup"):
            return True
        raise AssertionError(f"unexpected Bot API call {method}")

    async def aclose(self) -> None:
        raise AssertionError("a given client is never closed by the channel")


def updates(*names: str, first_id: int = 1) -> list[dict[str, Any]]:
    return [{"update_id": first_id + i, "message": MESSAGES[name]} for i, name in enumerate(names)]


class Harness:
    """A channel on ``data_dir`` against fresh fakes; tests reach it through
    the ``tg`` fixture."""

    messages = MESSAGES
    updates = staticmethod(updates)

    def __init__(self, host: FakeHost, data_dir: Path) -> None:
        self.host = host
        self.data_dir = data_dir

    @staticmethod
    def api(batches: list[Any] | None = None) -> FakeBotApi:
        return FakeBotApi(batches)

    def channel(self, api: FakeBotApi) -> TelegramChannel:
        return TelegramChannel(data_dir=self.data_dir, api=api)

    async def run(self, api: FakeBotApi) -> TelegramChannel:
        """Run a channel until ``api`` has served every batch; a given client
        stays usable for sends afterwards."""
        channel = self.channel(api)
        await asyncio.wait_for(channel.run(api.stop), 5)
        return channel

    async def receive(self, *names: str) -> list[prakta_sdk.InboundMessage]:
        await self.run(FakeBotApi([updates(*names)]))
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
def tg(host: FakeHost, tmp_path: Path) -> Harness:
    return Harness(host, tmp_path / "plugin-data" / "telegram")
