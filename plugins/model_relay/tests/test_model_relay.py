"""The relay source against a fake relay: what it lists, which format it
takes, and what remains when it is down."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

import prakta_sdk
from prakta_plugin_model_relay import check, relay

KEY = "sk-right"
MODELS = [{"id": "fast", "display_name": "Fast one", "context_length": 128_000}, {"id": "deep"}]


class Relay:
    """Serves ``/v1/models`` and the ``formats`` it has."""

    def __init__(self, *formats: str, models: Any = MODELS, prefix: str = "/v1") -> None:
        self.formats = formats or ("responses", "chat/completions", "messages")
        self.models = models
        self.prefix = prefix
        self.down = False
        self.requests: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(f"{request.method} {request.url.path}")
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if request.headers["authorization"] != f"Bearer {KEY}":
            return httpx.Response(401, json={"error": "bad key"})
        path = request.url.path
        if path == f"{self.prefix}/models" and self.models is not None:
            return httpx.Response(200, json={"data": self.models})
        if path in {f"{self.prefix}/{f}" for f in self.formats}:
            assert json.loads(request.content) == {}
            return httpx.Response(400, json={"error": "model is required"})
        return httpx.Response(404)


class Secrets:
    def __init__(self, key: str) -> None:
        self.key = key

    async def get(self, key: str) -> str:
        return self.key

    require = get


def context(tmp_path: Path, key: str = KEY, **settings: Any) -> prakta_sdk.PluginContext:
    return prakta_sdk.PluginContext(
        name="model_relay",
        settings={"address": "http://relay.example", "format": "auto", **settings},
        secrets=Secrets(key),
        data_dir=str(tmp_path),
    )


async def read(
    server: Relay, tmp_path: Path, *, key: str = KEY, **settings: Any
) -> prakta_sdk.ModelSource:
    ctx = context(tmp_path, key, **settings)
    return await relay(ctx, transport=httpx.MockTransport(server.handler))


@pytest.mark.parametrize("address", ["http://relay.example", "http://relay.example/v1/"])
async def test_the_list_and_the_format_are_found_from_the_address(
    tmp_path: Path, address: str
) -> None:
    source = await read(Relay(), tmp_path, address=address)
    assert (source.api, source.base_url) == ("openai_responses", "http://relay.example/v1")
    assert source.api_key == KEY
    assert source.models == (
        prakta_sdk.SourceModel("fast", "Fast one", 128_000),
        prakta_sdk.SourceModel("deep"),
    )


async def test_the_next_format_is_used_when_the_first_is_missing(tmp_path: Path) -> None:
    chat = await read(Relay("chat/completions", "messages"), tmp_path)
    assert chat.api == "openai_compat"
    anthropic = await read(Relay("messages"), tmp_path)
    assert (anthropic.api, anthropic.base_url) == ("anthropic", "http://relay.example")
    picked = await read(Relay(), tmp_path, format="anthropic")
    assert picked.api == "anthropic"
    own = await read(Relay(), tmp_path, address="https://api.anthropic.com")
    assert own.api == "anthropic"


@pytest.mark.parametrize(
    "key", ["context_window", "context_length", "max_input_tokens", "max_model_len"]
)
async def test_how_many_tokens_a_model_takes_is_read_by_every_name(
    tmp_path: Path, key: str
) -> None:
    source = await read(Relay(models=[{"id": "m", key: 262_144}]), tmp_path)
    assert source.models == (prakta_sdk.SourceModel("m", context_window=262_144),)


async def test_a_relay_without_a_v1_path(tmp_path: Path) -> None:
    source = await read(Relay(prefix="/api"), tmp_path, address="http://relay.example/api")
    assert source.base_url == "http://relay.example/api"
    assert len(source.models) == 2


async def test_models_the_relay_does_not_list(tmp_path: Path) -> None:
    source = await read(Relay(), tmp_path, extra_models=["fast", "hidden"])
    assert [m.id for m in source.models] == ["fast", "deep", "hidden"]
    assert source.models[0].title == "Fast one"
    silent = await read(Relay(models=None), tmp_path, extra_models=["hidden"])
    assert [m.id for m in silent.models] == ["hidden"]
    with pytest.raises(ValueError, match="模型列表"):
        await read(Relay(models=None), tmp_path)


async def test_what_it_had_is_used_while_it_is_down(tmp_path: Path) -> None:
    server = Relay()
    before = await read(server, tmp_path)
    server.down = True
    assert await read(server, tmp_path) == before
    # Not for other settings, and never with the key written down.
    with pytest.raises(Exception, match="无法连接"):
        await read(server, tmp_path, address="http://other.example")
    assert KEY not in (tmp_path / "models.json").read_text()


async def test_what_is_wrong_is_said_plainly(tmp_path: Path) -> None:
    await read(Relay(), tmp_path)
    with pytest.raises(ValueError, match="API Key 不正确"):
        await read(Relay(), tmp_path, key="sk-wrong")
    with pytest.raises(ValueError, match="http://"):
        await read(Relay(), tmp_path, address="relay.example")
    with pytest.raises(ValueError, match="不是模型接口"):
        await read(Relay("other", models=None), tmp_path)


async def test_check_counts_the_models_there_are_now(tmp_path: Path) -> None:
    server = Relay()
    transport = httpx.MockTransport(server.handler)
    done = await check(context(tmp_path), transport=transport)
    assert done == prakta_sdk.Check(True, "可用模型 2 个")
    wrong = await check(context(tmp_path, "sk-wrong"), transport=transport)
    assert not wrong.ok and "API Key" in wrong.text and "sk-wrong" not in wrong.text
    empty = await check(context(tmp_path, address=""), transport=transport)
    assert empty == prakta_sdk.Check(False, "未填写 Base URL")

    # What it had before does not count while it is down.
    await read(server, tmp_path)
    server.down = True
    down = await check(context(tmp_path), transport=transport)
    assert not down.ok and "无法连接" in down.text
