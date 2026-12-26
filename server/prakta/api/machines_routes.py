"""Machines, worker installs, workers and models."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from . import views
from .http import ApiError, body, created, ok, path, route, text

if TYPE_CHECKING:
    from .facade import Api


def _server_url(request: Request, value: str | None) -> str:
    """An external URL the daemon can reach, not the browser's request host
    when the API was reached through a local proxy."""
    candidate = (value or "").strip() or str(request.base_url).rstrip("/")
    try:
        parts = urlsplit(candidate)
        hostname = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ApiError(422, "invalid", f"invalid server_url: {exc}") from None
    if (
        parts.scheme not in ("http", "https")
        or not hostname
        or port == 0
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ApiError(422, "invalid", "server_url must be an http(s) origin without a path/query")
    return f"{parts.scheme}://{parts.netloc}"


server_url_from_request = _server_url


async def machine_rows(api: Api) -> list[dict[str, Any]]:
    """Every machine with its engines as last checked: a list never asks them."""
    counts = Counter(p["machine_id"] for p in await api.projects.list_projects())
    names = await views.worker_names(api)
    return [
        {
            **m,
            "project_count": counts.get(m["id"], 0),
            "workers": [
                views.install_view(c["worker"], m["id"], names.get(c["worker"]) or c["worker"], c)
                for c in api.workers.last_checks(m["id"])
            ],
        }
        for m in await api.machines.list_machines()
    ]


async def machine_view(api: Api, machine_id: str) -> dict[str, Any]:
    machine = await api.machines.get_machine(machine_id)
    projects = await api.projects.list_projects(machine_id=machine_id)
    return {
        **machine,
        "project_count": len(projects),
        "workers": await views.installs(api, machine_ids=[machine_id]),
    }


async def worker_install(
    api: Api, machine_id: str, worker_id: str, *, upgrade: bool = False
) -> dict[str, Any]:
    """Install/upgrade a worker engine on the machine via its plugin's declared
    command, then report its state. Workers without a managed command fall back
    to a check-only report (the UI shows the manual install hint)."""
    await api.machines.get_machine(machine_id)
    names = await views.worker_names(api)
    if worker_id not in names:
        raise KeyError(f"no worker {worker_id!r}")
    installed = await api.workers.install(worker_id, machine_id, upgrade=upgrade)
    if installed is not None:
        check = {
            "installed": installed.get("installed"),
            "version": installed.get("version"),
            "logged_in": installed.get("logged_in"),
            "detail": installed.get("detail"),
        }
        view = views.install_view(worker_id, machine_id, names[worker_id], check)
        view["install_code"] = installed.get("install_code")
        view["install_output"] = installed.get("install_output")
        return view
    check = await api.workers.check(worker_id, machine_id)
    return views.install_view(worker_id, machine_id, names[worker_id], check)


async def worker_view(api: Api, worker_id: str) -> dict[str, Any]:
    for worker in await views.workers(api):
        if worker["id"] == worker_id:
            return worker
    raise KeyError(f"no worker {worker_id!r}")


def routes(api: Api) -> list[BaseRoute]:
    async def list_machines(request: Request) -> Response:
        return ok({"items": await machine_rows(api)})

    async def create_machine(request: Request) -> Response:
        data = await body(request)
        joined = await api.machines.create_machine(
            server_url=_server_url(request, text(data, "server_url")),
            name=text(data, "name") or "",
            projects_dir=text(data, "projects_root") or "",
        )
        return created({**joined, "project_count": 0})

    async def get_machine(request: Request) -> Response:
        return ok(await machine_view(api, path(request, "machineId")))

    async def update_machine_route(request: Request) -> Response:
        machine_id = path(request, "machineId")
        data = await body(request)
        kwargs: dict[str, Any] = {}
        if "name" in data:
            kwargs["name"] = text(data, "name")
        if "projects_root" in data:
            kwargs["projects_dir"] = text(data, "projects_root")
        if "claude_config_dir" in data:
            kwargs["claude_config_dir"] = text(data, "claude_config_dir")
        if kwargs:
            await api.machines.update_machine(machine_id, **kwargs)
        return ok(await machine_view(api, machine_id))

    async def install_worker(request: Request) -> Response:
        install = await worker_install(
            api, path(request, "machineId"), path(request, "workerId"), upgrade=False
        )
        return ok(install, 202)

    async def upgrade_worker(request: Request) -> Response:
        install = await worker_install(
            api, path(request, "machineId"), path(request, "workerId"), upgrade=True
        )
        return ok(install)

    async def list_workers(request: Request) -> Response:
        return ok({"items": await views.workers(api)})

    async def update_worker(request: Request) -> Response:
        worker_id = path(request, "workerId")
        current = await worker_view(api, worker_id)
        plugin = current.get("plugin_id")
        if not plugin:
            raise ApiError(422, "invalid", f"worker {worker_id!r} has no settings")
        data = await body(request)
        fields = {f.get("key") for f in (await api.plugins.settings(plugin))["fields"]}
        values: dict[str, Any] = {}
        for field, key in (("default_model", "model"), ("default_effort", "effort")):
            if field not in data:
                continue
            if key not in fields:
                raise ApiError(422, "invalid", f"worker {worker_id!r} has no {field} setting")
            values[key] = data[field]
        if values:
            await api.plugins.update_settings(plugin, values)
        return ok(await worker_view(api, worker_id))

    async def get_models(request: Request) -> Response:
        return ok(await api.models.config())

    async def set_default_model(request: Request) -> Response:
        data = await body(request)
        try:
            await api.models.set_default(model=text(data, "model"), effort=text(data, "effort"))
        except (KeyError, ValueError) as exc:
            raise ApiError(422, "invalid", str(exc.args[0])) from None
        return ok(await api.models.config())

    async def set_usual_model(request: Request) -> Response:
        data = await body(request)
        try:
            await api.models.set_usual(
                text(data, "model", required=True) or "", bool(data.get("usual"))
            )
        except KeyError as exc:
            raise ApiError(422, "invalid", str(exc.args[0])) from None
        return ok(await api.models.config())

    async def set_context_window(request: Request) -> Response:
        data = await body(request)
        tokens = data.get("tokens")
        if "tokens" not in data or not (tokens is None or type(tokens) is int):
            raise ApiError(422, "invalid", "tokens is a whole number or null")
        try:
            await api.models.set_context_window(text(data, "model", required=True) or "", tokens)
        except (KeyError, ValueError) as exc:
            raise ApiError(422, "invalid", str(exc.args[0])) from None
        return ok(await api.models.config())

    async def refresh_models(request: Request) -> Response:
        await api.models.refresh()
        return ok(await api.models.config())

    machine = "/api/machines/{machineId}"
    return [
        route("/api/machines", list_machines, "GET"),
        route("/api/machines", create_machine, "POST"),
        route(machine, get_machine, "GET"),
        route(machine, update_machine_route, "PATCH"),
        route(machine + "/workers/{workerId}/install", install_worker, "POST"),
        route(machine + "/workers/{workerId}/upgrade", upgrade_worker, "POST"),
        route("/api/workers", list_workers, "GET"),
        route("/api/workers/{workerId}", update_worker, "PATCH"),
        route("/api/models", get_models, "GET"),
        route("/api/models/default", set_default_model, "PUT"),
        route("/api/models/usual", set_usual_model, "PUT"),
        route("/api/models/context-window", set_context_window, "PUT"),
        route("/api/models/refresh", refresh_models, "POST"),
    ]
