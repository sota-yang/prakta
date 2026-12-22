"""Lookups several route groups share: names for ids, the main machine,
worker descriptors. Mapping only; every fact comes from a facade."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import prakta_sdk
from prakta.agents import OWNER, AgentInfo, FileCommit
from prakta.machines import MachineHandle, MachineOffline
from prakta.models import EFFORTS

if TYPE_CHECKING:
    from .facade import Api

OWNER_ACTOR: dict[str, Any] = {"kind": "owner", "id": "owner", "name": "你"}
SYSTEM_ACTOR: dict[str, Any] = {"kind": "system", "id": "system", "name": "Prakta"}


def drop_none(data: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    """``data`` without the listed keys whose value is ``None`` (fields the
    contract marks optional but not nullable)."""
    return {k: v for k, v in data.items() if not (k in keys and v is None)}


async def default_model(api: Api) -> str:
    try:
        return await api.models.default_model()
    except LookupError:
        return ""


async def main_machine(api: Api) -> MachineHandle | None:
    """The main machine's live handle, or ``None`` while its daemon is away."""
    for machine in await api.machines.list_machines():
        if machine["is_main"]:
            with contextlib.suppress(MachineOffline, KeyError):
                return await api.machines.get(machine["id"])
            return None
    return None


async def agent_infos(api: Api) -> dict[str, AgentInfo]:
    return {info.id: info for info in await api.agents.list_agents()}


def agent_actor(info: AgentInfo | None, agent_id: str) -> dict[str, Any]:
    actor: dict[str, Any] = {
        "kind": "agent",
        "id": agent_id,
        "name": info.name if info else agent_id,
    }
    if info is not None and info.color:
        actor["color"] = info.color
    if info is not None and info.icon:
        actor["icon"] = info.icon
    return actor


def author_actor(author: str, agents: Mapping[str, AgentInfo]) -> dict[str, Any]:
    if author == OWNER:
        return dict(OWNER_ACTOR)
    return agent_actor(agents.get(author), author)


def commit_view(commit: FileCommit, agents: Mapping[str, AgentInfo]) -> dict[str, Any]:
    return {
        "id": commit.id,
        "short_id": commit.short_id,
        "at": commit.at.isoformat(),
        "author": author_actor(commit.author, agents),
        "message": commit.message,
        "files": list(commit.files),
    }


async def plugin_names(api: Api) -> dict[str, str]:
    """Plugin id -> display name."""
    return {p["id"]: p["name"] for p in await api.plugins.list_installed()}


async def worker_plugins(api: Api) -> dict[str, str]:
    """Worker name -> the plugin that brings it."""
    return {w.name: w.plugin for w in await api.plugins.workers()}


async def workers(api: Api) -> list[dict[str, Any]]:
    """Every loaded worker as the contract's ``Worker``: choices from the
    engine, defaults from its plugin's ``model``/``effort`` settings."""
    plugins = {p["id"]: p for p in await api.plugins.list_installed()}
    owners = await worker_plugins(api)
    out = []
    for listed in await api.workers.list_workers():
        name = str(listed["name"])
        plugin = owners.get(name)
        values: dict[str, Any] = {}
        if plugin is not None:
            with contextlib.suppress(KeyError):
                values = (await api.plugins.settings(plugin))["values"]
        models = [m for m in listed.get("models") or [] if isinstance(m, dict)]
        choices = [str(m["id"]) for m in models if m.get("id")]
        efforts = {e for m in models for e in m.get("effort") or ()}
        default = next((str(m["id"]) for m in models if m.get("default")), None)
        effort = values.get("effort")
        descriptor = plugins.get(plugin or "", {})
        out.append(
            {
                "id": name,
                "name": descriptor.get("name") or name,
                "icon": descriptor.get("icon") or name,
                "default_model": str(values.get("model") or default or (choices or [""])[0]),
                "default_effort": effort if effort in EFFORTS else None,
                "model_choices": choices,
                "effort_choices": [e for e in EFFORTS if e in efforts] or list(EFFORTS),
                "enabled": bool(descriptor.get("enabled", True)) and not listed.get("error"),
                "plugin_id": plugin,
                "error": listed.get("error"),
            }
        )
    return [drop_none(w, "plugin_id") for w in out]


async def worker_names(api: Api) -> dict[str, str]:
    return {w["id"]: w["name"] for w in await workers(api)}


async def worker_icons(api: Api) -> dict[str, str]:
    return {w["id"]: str(w.get("icon") or w["id"]) for w in await workers(api)}


def install_view(
    worker_id: str, machine_id: str, name: str, check: Mapping[str, Any]
) -> dict[str, Any]:
    """``WorkerInstall`` from a worker's ``check`` on a machine."""
    return {
        "worker_id": worker_id,
        "machine_id": machine_id,
        "name": name,
        "version": check.get("version") or None,
        "state": "installed" if check.get("installed") else "missing",
        "status_text": check.get("detail") or None,
        "logged_in": bool(check.get("logged_in")),
        "latest_version": None,
    }


async def installs(
    api: Api, *, worker_ids: Iterable[str] | None = None, machine_ids: Iterable[str] | None = None
) -> list[dict[str, Any]]:
    """Each worker's install state on each machine; an offline machine is
    reported, not checked."""
    names = await worker_names(api)
    wanted = list(worker_ids) if worker_ids is not None else list(names)
    machines = await api.machines.list_machines()
    if machine_ids is not None:
        keep = set(machine_ids)
        machines = [m for m in machines if m["id"] in keep]
    out = []
    for machine in machines:
        for worker in wanted:
            if machine["status"] != "online":
                out.append(
                    {
                        "worker_id": worker,
                        "machine_id": machine["id"],
                        "name": names.get(worker, worker),
                        "state": "error",
                        "status_text": "machine offline",
                    }
                )
                continue
            try:
                check = await api.workers.check(worker, machine["id"])
            except (MachineOffline, KeyError) as exc:
                out.append(
                    {
                        "worker_id": worker,
                        "machine_id": machine["id"],
                        "name": names.get(worker, worker),
                        "state": "error",
                        "status_text": str(exc),
                    }
                )
                continue
            out.append(install_view(worker, machine["id"], names.get(worker, worker), check))
    return out


async def schedule_view(
    schedule: Mapping[str, Any], agents: Mapping[str, AgentInfo]
) -> dict[str, Any]:
    agent_id = str(schedule.get("agent_id") or "")
    view = dict(schedule)
    view["agent"] = agent_actor(agents.get(agent_id), agent_id) if agent_id else None
    return drop_none(view, "plugin_id")


def panel_target_branch(
    branch: Mapping[str, Any], machine: prakta_sdk.Machine | None
) -> prakta_sdk.PanelTarget:
    return prakta_sdk.PanelTarget(
        kind="branch",
        id=str(branch["id"]),
        machine=machine,
        path=str(branch.get("worktree_path") or ""),
        branch=str(branch.get("name") or ""),
        base=str(branch.get("base") or ""),
    )
