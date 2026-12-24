"""Installed plugins, the market, plugin settings and row actions."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from prakta.plugins import InvalidSettings

from . import views
from .http import ApiError, body, created, no_content, ok, path, query, route

if TYPE_CHECKING:
    from .facade import Api


PAGE_COPY = ("examples", "abilities", "limits", "opens")


def _plugin_row(item: dict[str, Any]) -> dict[str, Any]:
    """The ``Plugin`` schema: only contract fields, with ``error`` a bool."""
    out = {
        "id": item["id"],
        "kind": item["kind"],
        "name": item["name"],
        "enabled": bool(item["enabled"]),
        "icon": item.get("icon") or None,
        "sub": item.get("sub") or None,
        "desc": item.get("desc") or None,
        "bundled": bool(item.get("bundled")),
        "builtin": bool(item.get("builtin")),
        "included": bool(item.get("included")),
        "error": bool(item.get("error")),
        "version": item.get("version"),
        "update": item.get("update"),
        "source": item.get("source"),
        "source_commit": item.get("source_commit"),
        "channels": item.get("channels") or [],
        "has_settings": bool(item.get("has_settings")),
        "needs_configuration": bool(item.get("needs_configuration")),
        "restart_required": bool(item.get("restart_required")),
        "brings": sorted(kind for kind, items in (item.get("brings") or {}).items() if items),
        **{key: item.get(key) for key in PAGE_COPY},
    }
    return {k: v for k, v in out.items() if v is not None or k in ("id", "kind", "name", "enabled")}


def _check_view(result: dict[str, Any]) -> dict[str, Any]:
    return {**result, "plugin": _plugin_row(result["plugin"])}


async def plugin_detail(api: Api, plugin_id: str) -> dict[str, Any]:
    item = await api.plugins.get(plugin_id)
    out = _plugin_row(item)
    out["sections"] = item.get("sections") or []
    channels = item.get("channels") or []
    out["routes"] = (
        [b for b in await api.routing.list_bindings() if b.get("channel") in channels]
        if channels
        else []
    )
    workers = await views.workers(api)
    out["worker"] = next((w for w in workers if w.get("plugin_id") == plugin_id), None)
    worker = out["worker"]
    out["installs"] = await views.installs(api, worker_ids=[worker["id"]]) if worker else []
    infos = await views.agent_infos(api)
    schedules = await api.schedules.list_schedules(plugin_name=plugin_id)
    out["schedules"] = [await views.schedule_view(s, infos) for s in schedules]
    settings = await api.plugins.settings(plugin_id)
    out["settings_schema"] = settings["fields"]
    out["manifest"] = item["manifest"]
    out["problems"] = item["problems"]
    out["path"] = item["path"]
    return out


async def market_entry_view(api: Api, entry: dict[str, Any]) -> dict[str, Any]:
    """``MarketEntry`` with the contract's need/give arrays."""
    needs = [
        {
            "label": str(n.get("label") or n.get("title") or n.get("key") or ""),
            **{k: v for k, v in n.items() if k not in ("label",)},
        }
        for n in entry.get("needs") or []
    ]
    return {
        "id": entry["id"],
        "kind": entry.get("kind") or "capability",
        "icon": entry.get("icon") or "",
        "name": entry["name"],
        "desc": entry.get("desc") or "",
        "source": entry["source"],
        "version": entry.get("version") or "",
        "source_commit": entry.get("source_commit") or "",
        "needs_after_install": needs,
        "gives": entry.get("gives") or [],
        "installed": bool(entry.get("installed")),
        **{key: entry[key] for key in PAGE_COPY if key in entry},
    }


async def run_action(
    api: Api, plugin_id: str, action_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    """A button of the plugin's own page: look for an update, or write the
    credentials it asked for."""
    item = await api.plugins.get(plugin_id)
    if action_id in ("check_update",):
        await api.plugins.check_update(plugin_id)
        return {"ok": True, "message": None, "plugin": _plugin_row(item)}
    if action_id in ("relogin", "login", "fill", "change"):
        # Credential actions write the secrets the form submitted; without a
        # body there is nothing server-side to invoke.
        if data:
            secrets = {k: v for k, v in data.items() if not isinstance(v, (dict, list))}
            with contextlib.suppress(InvalidSettings):
                await api.plugins.update_settings(plugin_id, secrets)
        return {
            "ok": True,
            "message": None,
            "plugin": _plugin_row(await api.plugins.get(plugin_id)),
        }
    raise ApiError(422, "unsupported_action", f"plugin {plugin_id!r} has no action {action_id!r}")


def routes(api: Api) -> list[BaseRoute]:
    async def list_plugins(request: Request) -> Response:
        items = await api.plugins.list_installed(kind=query(request, "kind"), q=query(request, "q"))
        return ok({"items": [_plugin_row(p) for p in items]})

    async def list_found(request: Request) -> Response:
        return ok({"items": [_check_view(r) for r in await api.plugins.found()]})

    async def connect_plugin(request: Request) -> Response:
        return ok(_check_view(await api.plugins.connect(path(request, "pluginId"))))

    async def list_plugin_accounts(request: Request) -> Response:
        return ok({"items": await api.plugins.accounts(path(request, "pluginId"))})

    async def get_plugin_account(request: Request) -> Response:
        return ok(
            await api.plugins.account(path(request, "pluginId"), path(request, "accountName"))
        )

    async def sign_in_to_account(request: Request) -> Response:
        return ok(
            await api.plugins.sign_in(path(request, "pluginId"), path(request, "accountName"))
        )

    async def cancel_sign_in(request: Request) -> Response:
        return ok(
            await api.plugins.cancel_sign_in(
                path(request, "pluginId"), path(request, "accountName")
            )
        )

    async def get_plugin(request: Request) -> Response:
        return ok(await plugin_detail(api, path(request, "pluginId")))

    async def uninstall_plugin(request: Request) -> Response:
        await api.plugins.uninstall(path(request, "pluginId"))
        return no_content()

    async def enable_plugin(request: Request) -> Response:
        return ok(_plugin_row(await api.plugins.enable(path(request, "pluginId"))))

    async def disable_plugin(request: Request) -> Response:
        return ok(_plugin_row(await api.plugins.disable(path(request, "pluginId"))))

    async def reload_plugin(request: Request) -> Response:
        return ok(_plugin_row(await api.plugins.reread(path(request, "pluginId"))))

    async def update_plugin(request: Request) -> Response:
        return ok(_plugin_row(await api.plugins.update(path(request, "pluginId"))))

    async def check_plugin_update(request: Request) -> Response:
        state = await api.plugins.check_update(path(request, "pluginId"))
        return ok(
            {
                "current_version": state.get("current_version") or "",
                "update": state.get("update"),
            }
        )

    async def get_plugin_settings(request: Request) -> Response:
        return ok(await api.plugins.settings(path(request, "pluginId")))

    async def update_plugin_settings(request: Request) -> Response:
        data = await body(request)
        return ok(await api.plugins.update_settings(path(request, "pluginId"), data))

    async def plugin_action(request: Request) -> Response:
        data = await body(request)
        return ok(await run_action(api, path(request, "pluginId"), path(request, "actionId"), data))

    async def list_market_sources(request: Request) -> Response:
        return ok({"items": await api.plugins.list_markets()})

    async def add_market_source(request: Request) -> Response:
        data = await body(request)
        repo = data.get("repo") or data.get("url")
        if not isinstance(repo, str) or not repo:
            raise ApiError(422, "invalid", "repo is required")
        url_value = data.get("url")
        url = url_value if isinstance(url_value, str) and url_value else repo
        branch_value = data.get("branch")
        branch = branch_value if isinstance(branch_value, str) and branch_value else "main"
        return created(await api.plugins.add_market(url, branch=branch))

    async def list_market_entries(request: Request) -> Response:
        entries = await api.plugins.list_market_entries(
            source=query(request, "source"),
            kind=query(request, "kind"),
            q=query(request, "q"),
        )
        return ok({"items": [await market_entry_view(api, e) for e in entries]})

    async def get_market_entry(request: Request) -> Response:
        return ok(
            await market_entry_view(api, await api.plugins.market_entry(path(request, "entryId")))
        )

    async def install_market_entry(request: Request) -> Response:
        result = await api.plugins.install(path(request, "entryId"))
        return created(
            {
                "plugin": _plugin_row(result["plugin"]),
                "needs_configuration": bool(result.get("needs_configuration")),
                "message": result.get("message"),
            }
        )

    plugin = "/api/plugins/{pluginId}"
    return [
        route("/api/plugins", list_plugins, "GET"),
        route("/api/plugins/found", list_found, "GET"),
        route(plugin, get_plugin, "GET"),
        route(plugin, uninstall_plugin, "DELETE"),
        route(plugin + "/enable", enable_plugin, "POST"),
        route(plugin + "/disable", disable_plugin, "POST"),
        route(plugin + "/connect", connect_plugin, "POST"),
        route(plugin + "/accounts", list_plugin_accounts, "GET"),
        route(plugin + "/accounts/{accountName}", get_plugin_account, "GET"),
        route(plugin + "/accounts/{accountName}/sign-in", sign_in_to_account, "POST"),
        route(plugin + "/accounts/{accountName}/sign-in", cancel_sign_in, "DELETE"),
        route(plugin + "/reload", reload_plugin, "POST"),
        route(plugin + "/update", update_plugin, "POST"),
        route(plugin + "/check-update", check_plugin_update, "POST"),
        route(plugin + "/settings", get_plugin_settings, "GET"),
        route(plugin + "/settings", update_plugin_settings, "PUT"),
        route(plugin + "/actions/{actionId}", plugin_action, "POST"),
        route("/api/market/sources", list_market_sources, "GET"),
        route("/api/market/sources", add_market_source, "POST"),
        route("/api/market/entries", list_market_entries, "GET"),
        route("/api/market/entries/{entryId}", get_market_entry, "GET"),
        route("/api/market/entries/{entryId}/install", install_market_entry, "POST"),
    ]
