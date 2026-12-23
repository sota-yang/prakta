"""General, appearance and about settings pages."""

from __future__ import annotations

import contextlib
import os
from importlib.metadata import version as package_version
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

import prakta_sdk
from prakta import __version__
from prakta.config import Config
from prakta.ops import OpsError

from . import store, targets, views
from .http import ApiError, body, ok, route, text

if TYPE_CHECKING:
    from .facade import Api

THEMES = ("auto", "light", "dark")
MODES = ("simple", "pro")
#: What a quick tier asks of the default coder's default model when its
#: plugin marks no model for that tier.
TIER_EFFORTS = {"fast": "low", "balanced": "medium", "deep": "high"}


def _address(request: Request) -> str:
    host = request.headers.get("host") or "127.0.0.1:7820"
    return f"{request.url.scheme}://{host}"


def _database_label(dsn: str) -> str:
    """A credential-free display form of the DSN."""
    if "://" in dsn:
        scheme, rest = dsn.split("://", 1)
        if "@" in rest:
            rest = rest.rsplit("@", 1)[1]
        return f"{scheme}://{rest}"
    return dsn


def _nearest_effort(model: dict[str, Any], wanted: str) -> str | None:
    """The strongest effort of the model not above ``wanted``."""
    order = prakta_sdk.EFFORTS
    offered = [e for e in order if e in model["efforts"]]
    below = [e for e in offered if order.index(e) <= order.index(wanted)]
    return (below or offered[:1] or [None])[-1]


async def quick_tiers(api: Api) -> list[dict[str, Any]]:
    """The three quick choices of the model picker: what the owner saved, else
    from the default coder. A saved choice whose model is gone counts as unset."""
    workers = [w for w in await views.workers(api) if w["enabled"] and w["models"]]
    by_id = {w["id"]: w for w in workers}
    raw = await store.get(api.db, store.TIERS)
    saved: dict[str, Any] = raw if isinstance(raw, dict) else {}
    coder = by_id.get(await targets.default_coder(api, workers))
    out = []
    for tier in prakta_sdk.TIERS:
        choice = saved.get(tier) or {}
        worker = by_id.get(str(choice.get("worker")))
        model = next(
            (m for m in (worker or {}).get("models", []) if m["id"] == choice.get("model")), None
        )
        effort = choice.get("effort")
        custom = model is not None
        if model is None:
            if coder is None:
                continue
            worker = coder
            model = next((m for m in coder["models"] if m["tier"] == tier), None) or next(
                (m for m in coder["models"] if m["id"] == coder["default_model"]),
                coder["models"][0],
            )
            effort = model["default_effort"] if model["tier"] == tier else None
        if effort not in model["efforts"]:
            effort = _nearest_effort(model, TIER_EFFORTS[tier])
        assert worker is not None
        out.append(
            {
                "tier": tier,
                "worker": worker["id"],
                "model": model["id"],
                "effort": effort,
                "custom": custom,
            }
        )
    return out


async def _save_tiers(api: Api, raw: Any) -> None:
    """Merge ``{tier: {worker, model, effort} | null}``; null returns a tier to
    its default."""
    if not isinstance(raw, dict):
        raise ApiError(422, "invalid", "quick_tiers must be an object")
    current = await store.get(api.db, store.TIERS)
    saved = dict(current) if isinstance(current, dict) else {}
    models = {(w["id"], m["id"]): m for w in await views.workers(api) for m in w["models"]}
    for tier, choice in raw.items():
        if tier not in prakta_sdk.TIERS:
            raise ApiError(422, "invalid", f"unknown tier {tier!r}")
        if choice is None:
            saved.pop(tier, None)
            continue
        fields = choice if isinstance(choice, dict) else {}
        model = models.get((str(fields.get("worker")), str(fields.get("model"))))
        if model is None:
            raise ApiError(422, "invalid", f"tier {tier!r}: no such worker and model")
        effort = fields.get("effort")
        if effort is not None and effort not in model["efforts"]:
            raise ApiError(422, "invalid", f"tier {tier!r}: {model['id']} has no effort {effort!r}")
        saved[tier] = {"worker": fields["worker"], "model": fields["model"], "effort": effort}
    await store.put(api.db, store.TIERS, saved)


async def general_settings(api: Api) -> dict[str, Any]:
    fallback = await store.get(api.db, store.FALLBACK_AGENT)
    default_coder = await store.get(api.db, store.DEFAULT_CODER)
    notify = await api.asks.notify_target()
    try:
        default_model = await api.models.default_model()
    except LookupError:
        default_model = ""
    try:
        backup_dir = str(await api.ops.backup_dir())
    except Exception:  # noqa: BLE001 -- settings page must render even before ops state
        backup_dir = str(Config.from_env().home / "backups")
    choices = ["web"]
    with contextlib.suppress(Exception):  # channels are optional contributions
        choices += [c for c in await api.routing.active_channels() if c != "web"]
    unreachable = [
        c
        for c in choices[1:]
        if not (c == notify["channel"] and notify["chat_id"])
        and not await api.routing.owner_dm_chat(c)
    ]
    self_upgrade, rollback_verified = False, False
    with contextlib.suppress(Exception):  # ops state may not exist yet
        self_upgrade = await api.ops.self_upgrade_enabled()
        rollback_verified = await api.ops.rollback_verified() is not None
    return {
        "fallback_agent": str(fallback or ""),
        "default_coder": str(default_coder or ""),
        "notify_channel": notify["channel"],
        "notify_choices": choices,
        "notify_unreachable": unreachable,
        "default_model": default_model,
        "backup_dir": backup_dir,
        "self_upgrade": self_upgrade,
        "rollback_verified": rollback_verified,
        "quick_tiers": await quick_tiers(api),
    }


async def update_general(api: Api, request: Request) -> dict[str, Any]:
    data = await body(request)
    if "fallback_agent" in data:
        value = text(data, "fallback_agent") or ""
        await store.put(api.db, store.FALLBACK_AGENT, value)
        api.routing.fallback_agent = value
    if "default_coder" in data:
        await store.put(api.db, store.DEFAULT_CODER, text(data, "default_coder") or "")
    if "default_model" in data:
        model = text(data, "default_model") or ""
        if model:
            try:
                await api.models.set_default_model(model)
            except KeyError:
                raise ApiError(422, "invalid", f"no enabled model {model!r}") from None
    if "notify_channel" in data:
        channel = text(data, "notify_channel") or "web"
        chat_id = text(data, "notify_chat_id") or ""
        if channel != "web" and not chat_id:
            chat_id = await api.routing.owner_dm_chat(channel) or ""
        await api.asks.set_notify_target(channel, chat_id)
    if "quick_tiers" in data:
        await _save_tiers(api, data["quick_tiers"])
    if "backup_dir" in data:
        path = text(data, "backup_dir") or ""
        try:
            api.noeta_host.protect(await api.ops.set_backup_dir(path))
        except ValueError as exc:
            raise ApiError(422, "invalid", str(exc)) from None
    enabled = data.get("self_upgrade", data.get("self_upgrade_enabled"))
    if enabled is not None:
        try:
            await api.ops.set_self_upgrade_enabled(bool(enabled))
        except OpsError as exc:
            raise ApiError(409, "conflict", str(exc)) from None
    return await general_settings(api)


async def appearance(api: Api) -> dict[str, Any]:
    theme = await store.get(api.db, store.THEME)
    if theme not in THEMES:
        theme = "auto"
    mode = await store.get(api.db, store.MODE)
    if mode not in MODES:
        mode = "simple"
    return {"theme": theme, "mode": mode, "storage_key": "prakta-theme"}


async def ops_status(api: Api) -> dict[str, Any]:
    return await api.ops.status(connected_machine_ids=api.machines.connected_ids())


async def _about(api: Api, request: Request) -> dict[str, Any]:
    config = Config.from_env()
    try:
        noeta_version = package_version("noeta")
    except Exception:  # noqa: BLE001 -- diagnostics only
        noeta_version = "unknown"
    systemd = bool(os.environ.get("XDG_RUNTIME_DIR")) and Path("/run/systemd/system").exists()
    health = await ops_status(api)
    return {
        "prakta": __version__,
        "noeta": noeta_version,
        "address": _address(request),
        "data_dir": str(config.data_dir),
        "database": _database_label(api.db.dsn),
        "database_status": health["database"]["status"],
        "autostart": "systemd" if systemd else "manual",
        "autostart_status": health["service"]["enabled"] if systemd else "disabled",
        "ops": health,
    }


def routes(api: Api) -> list[BaseRoute]:
    async def get_general(request: Request) -> Response:
        return ok(await general_settings(api))

    async def put_general(request: Request) -> Response:
        return ok(await update_general(api, request))

    async def get_appearance(request: Request) -> Response:
        return ok(await appearance(api))

    async def put_appearance(request: Request) -> Response:
        data = await body(request)
        fields = {"theme": (store.THEME, THEMES), "mode": (store.MODE, MODES)}
        given = {name: data[name] for name in fields if data.get(name) is not None}
        if not given:
            raise ApiError(422, "invalid", "give theme or mode")
        for name, value in given.items():
            if value not in fields[name][1]:
                raise ApiError(
                    422, "invalid", f"{name} must be one of {', '.join(fields[name][1])}"
                )
        for name, value in given.items():
            await store.put(api.db, fields[name][0], value)
        return ok(await appearance(api))

    async def get_about(request: Request) -> Response:
        return ok(await _about(api, request))

    async def get_ops_status(request: Request) -> Response:
        return ok(await ops_status(api))

    return [
        route("/api/settings/general", get_general, "GET"),
        route("/api/settings/general", put_general, "PUT"),
        route("/api/settings/appearance", get_appearance, "GET"),
        route("/api/settings/appearance", put_appearance, "PUT"),
        route("/api/settings/about", get_about, "GET"),
        route("/api/ops/status", get_ops_status, "GET"),
    ]
