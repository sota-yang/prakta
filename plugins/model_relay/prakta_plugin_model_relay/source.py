# ruff: noqa: RUF001
"""Finding out what an address offers: its models and the formats it takes."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, cast

import httpx

import prakta_sdk
from prakta_sdk import ModelSource, SourceModel
from prakta_sdk.contributions import ModelApi

TIMEOUT = 10.0
CHECK_SECONDS = 10.0
#: The names under which lists say how many tokens a model takes.
WINDOW_KEYS = ("context_window", "context_length", "max_input_tokens", "max_model_len")
#: What each format is asked at. Tried in this order: the first one a relay
#: has is the one that passes a model's strength on most faithfully.
ENDPOINTS: dict[str, str] = {
    "openai_responses": "responses",
    "openai_compat": "chat/completions",
    "anthropic": "messages",
}


class NoAnswer(Exception):
    """The address cannot be reached or is broken right now."""


async def check(
    ctx: prakta_sdk.PluginContext, *, transport: httpx.AsyncBaseTransport | None = None
) -> prakta_sdk.Check:
    """Whether the address answers with models now, remembered ones aside."""
    try:
        async with asyncio.timeout(CHECK_SECONDS):
            source = await relay(ctx, transport=transport, remember=False)
    except TimeoutError:
        return prakta_sdk.Check(False, "没有响应：检查 Base URL 和网络")
    except (ValueError, NoAnswer) as exc:
        return prakta_sdk.Check(False, str(exc))
    return prakta_sdk.Check(True, f"可用模型 {len(source.models)} 个")


async def relay(
    ctx: prakta_sdk.PluginContext,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    remember: bool = True,
) -> ModelSource:
    """What the relay in the settings has now. While it is down, what it had
    when it last answered, unless ``remember`` is off."""
    address = str(ctx.settings.get("address") or "").strip().rstrip("/")
    if not address:
        raise ValueError("未填写 Base URL")
    if not address.startswith(("http://", "https://")):
        raise ValueError("Base URL 要以 http:// 或 https:// 开头")
    key = await ctx.secret("API_KEY")
    wanted = str(ctx.settings.get("format") or "auto")
    try:
        host = httpx.URL(address).host
    except httpx.InvalidURL as exc:
        raise ValueError(f"Base URL 格式不正确：{exc}") from None
    if wanted == "auto" and host.endswith("anthropic.com"):
        # Its OpenAI format ignores the strength.
        wanted = "anthropic"
    remembered = Path(ctx.data_dir) / "models.json"
    settings = hashlib.sha256(f"{address}\n{wanted}\n{key}".encode()).hexdigest()
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as http:
        try:
            found = await _ask(http, address, key, wanted)
        except NoAnswer as exc:
            found = _recall(remembered, settings) if remember else None
            if found is None:
                raise
            ctx.log.warning("%s; using the models it had before", exc)
        else:
            if remember:
                _remember(remembered, {**found, "settings": settings})
    models = {m["id"]: SourceModel(**m) for m in found["models"]}
    for name in ctx.settings.get("extra_models") or []:
        models.setdefault(name, SourceModel(id=name))
    if not models:
        raise ValueError("没有返回模型列表：在 其他模型 中填写模型名")
    return ModelSource(
        api=cast(ModelApi, found["api"]),
        base_url=found["base_url"],
        api_key=key,
        models=tuple(models.values()),
    )


async def _ask(http: httpx.AsyncClient, address: str, key: str, wanted: str) -> dict[str, Any]:
    """``{api, base_url, models}`` of ``address``, given with or without the
    ``/v1`` its endpoints are under."""
    headers = {
        "Authorization": f"Bearer {key}",
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
    }
    bases = [address] if address.endswith("/v1") else [f"{address}/v1", address]
    listed: list[dict[str, Any]] = []
    for base in bases:
        answer = await _send(http, "GET", f"{base}/models?limit=1000", headers)
        listed = _models(answer)
        if listed:
            bases = [base]
            break
    for base in bases:
        apis = [wanted] if wanted in ENDPOINTS else list(ENDPOINTS)
        # An empty request costs nothing: it is refused where the format
        # exists and not found where it does not.
        answers = await asyncio.gather(
            *(_send(http, "POST", f"{base}/{ENDPOINTS[api]}", headers, json={}) for api in apis)
        )
        for api, answer in zip(apis, answers, strict=True):
            if answer.status_code not in (404, 405):
                # The runtime puts /v1 in front of the Anthropic endpoint itself.
                url = base.removesuffix("/v1") if api == "anthropic" else base
                return {"api": api, "base_url": url, "models": listed}
    raise ValueError("这个地址不是模型接口：检查 Base URL 和接口协议")


async def _send(
    http: httpx.AsyncClient, method: str, url: str, headers: dict[str, str], **kw: Any
) -> httpx.Response:
    try:
        answer = await http.request(method, url, headers=headers, **kw)
    except httpx.HTTPError as exc:
        raise NoAnswer(f"无法连接：{str(exc) or type(exc).__name__}") from None
    if answer.status_code in (401, 403):
        raise ValueError("API Key 不正确或没有权限")
    if answer.status_code >= 500:
        raise NoAnswer(f"服务返回错误 {answer.status_code}")
    return answer


def _models(answer: httpx.Response) -> list[dict[str, Any]]:
    try:
        entries = answer.json()["data"] if answer.status_code == 200 else []
    except (ValueError, KeyError, TypeError):
        return []
    out = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        name = str(entry["id"])
        title = str(entry.get("display_name") or entry.get("name") or "")
        window = next((entry[key] for key in WINDOW_KEYS if entry.get(key)), 0)
        out.append(
            {
                "id": name,
                "title": title if title != name else "",
                "context_window": window if isinstance(window, int) else 0,
            }
        )
    return out


def _recall(path: Path, settings: str) -> dict[str, Any] | None:
    try:
        kept = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return kept if kept.get("settings") == settings else None


def _remember(path: Path, found: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
        json.dump(found, f, ensure_ascii=False)
    os.replace(f.name, path)
