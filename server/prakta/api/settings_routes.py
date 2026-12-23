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

from prakta import __version__
from prakta.config import Config
from prakta.ops import OpsError

from . import store
from .http import ApiError, body, ok, route, text

if TYPE_CHECKING:
    from .facade import Api

THEMES = ("auto", "light", "dark")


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
        "quiet_hours": await api.asks.quiet_hours(),
        "default_model": default_model,
        "backup_dir": backup_dir,
        "timezone": api.usage.timezone_name or api.schedules.timezone,
        "self_upgrade": self_upgrade,
        "rollback_verified": rollback_verified,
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
                await api.models.set_default(model=model)
            except KeyError:
                raise ApiError(422, "invalid", f"no model {model!r}") from None
    if "notify_channel" in data:
        channel = text(data, "notify_channel") or "web"
        chat_id = text(data, "notify_chat_id") or ""
        if channel != "web" and not chat_id:
            chat_id = await api.routing.owner_dm_chat(channel) or ""
        await api.asks.set_notify_target(channel, chat_id)
    if isinstance(data.get("quiet_hours"), dict):
        try:
            await api.asks.set_quiet_hours(data["quiet_hours"])
        except ValueError as exc:
            raise ApiError(422, "invalid", str(exc)) from None
    if "timezone" in data:
        name = text(data, "timezone") or ""
        try:
            await api.usage.save_timezone(name)
        except ValueError as exc:
            raise ApiError(422, "invalid", str(exc)) from None
        await api.schedules.move_timezone(name)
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
    return {
        "theme": theme,
        "movement": await store.get(api.db, store.MOVEMENT) is not False,
        "hidden_views": await store.get(api.db, store.HIDDEN_VIEWS) or [],
        "storage_key": "prakta-theme",
    }


def _appearance_change(data: dict[str, Any]) -> dict[str, Any]:
    """The checked fields of an appearance update by their stored key."""
    changes: dict[str, Any] = {}
    theme = data.get("theme")
    if theme is not None:
        if theme not in THEMES:
            raise ApiError(422, "invalid", f"theme must be one of {', '.join(THEMES)}")
        changes[store.THEME] = theme
    movement = data.get("movement")
    if movement is not None:
        if not isinstance(movement, bool):
            raise ApiError(422, "invalid", "movement must be true or false")
        changes[store.MOVEMENT] = movement
    hidden = data.get("hidden_views")
    if hidden is not None:
        if not isinstance(hidden, list) or not all(isinstance(v, str) and "@" in v for v in hidden):
            raise ApiError(422, "invalid", "hidden_views is a list of <view id>@<place>")
        changes[store.HIDDEN_VIEWS] = sorted(set(hidden))
    if not changes:
        raise ApiError(422, "invalid", "nothing to change")
    return changes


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
        for key, value in _appearance_change(await body(request)).items():
            await store.put(api.db, key, value)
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
