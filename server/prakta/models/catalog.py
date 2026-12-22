"""Catalog values, validation and noeta provider construction."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import noeta

EFFORTS = ("low", "medium", "high")
#: Kinds noeta builds through its public ``noeta.provider(family, …)``.
NOETA_KINDS = ("anthropic", "openai_compat", "openai_responses")
#: Kinds a registered factory may serve (``prakta.providers.family``).
FACTORY_KINDS = ("scripted", "other")
DEFAULT_KIND = "openai_compat"

#: ``factory(base_url=…, api_key=…) -> noeta Provider``.
ProviderFactory = Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CatalogModel:
    """One selectable model. ``name`` is the display name ("" shows the id)."""

    id: str
    provider_id: str | None
    name: str = ""
    efforts: tuple[str, ...] = ()
    context_window: int = 0
    enabled: bool = True
    is_default: bool = False


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    id: str
    kind: str
    base_url: str
    enabled: bool
    api_key: str = field(default="", repr=False)


def slug(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", name.lower())
    return "-".join(words)[:32].strip("-") or "provider"


def mask_key(key: str) -> str | None:
    """``sk-…41f`` for display; short keys show nothing of themselves."""
    if not key:
        return None
    return f"{key[:3]}…{key[-3:]}" if len(key) >= 12 else "…"


def text_field(body: Mapping[str, Any], name: str, *, required: bool = False) -> str | None:
    if name not in body or body[name] is None:
        if required:
            raise ValueError(f"{name} is required")
        return None
    value = body[name]
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{name} must not be empty")
    return value


def endpoint_field(body: Mapping[str, Any]) -> str | None:
    value = text_field(body, "endpoint")
    if value:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("endpoint must be an http(s) URL")
    return value


def model_ids(body: Mapping[str, Any]) -> list[str] | None:
    if body.get("models") is None:
        return None
    value = body["models"]
    if not isinstance(value, list) or not all(isinstance(m, str) and m.strip() for m in value):
        raise ValueError("models must be a list of model ids")
    return list(dict.fromkeys(m.strip() for m in value))


def check_efforts(efforts: tuple[str, ...]) -> tuple[str, ...]:
    unknown = [e for e in efforts if e not in EFFORTS]
    if unknown:
        raise ValueError(f"unknown efforts {unknown}; expected some of {list(EFFORTS)}")
    return tuple(e for e in EFFORTS if e in efforts)


def check_buildable(kind: str, base_url: str, api_key: str, factories: Mapping[str, Any]) -> None:
    """Reject settings noeta would refuse at the first model call."""
    if kind in factories:
        return
    if kind not in NOETA_KINDS:
        raise ValueError(f"kind must be one of {list(NOETA_KINDS)}")
    if kind in ("openai_compat", "openai_responses") and not base_url:
        raise ValueError(f"a {kind} provider needs an endpoint")
    if kind == "openai_responses" and not api_key:
        raise ValueError("an openai_responses provider needs an api_key")


def build_provider(config: ProviderConfig, factories: Mapping[str, ProviderFactory]) -> Any:
    """A noeta Provider for ``config``. Without a key noeta falls back to
    ``ANTHROPIC_API_KEY`` / ``OPENAI_API_KEY`` from the environment."""
    base_url = config.base_url or None
    api_key = config.api_key or None
    factory = factories.get(config.kind)
    if factory is not None:
        return factory(base_url=base_url, api_key=api_key)
    if config.kind not in NOETA_KINDS:
        raise ValueError(f"no provider factory is registered for kind {config.kind!r}")
    return noeta.provider(config.kind, base_url=base_url, api_key=api_key)
