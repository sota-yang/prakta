"""What plugins show, do and report, and what each Bot may use of them."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

import prakta_sdk
from prakta.plugins import ActionFailed, InvalidSettings, PluginAction

from .http import ApiError, body, not_found, ok, owner_only, path, query, route, text
from .sessions_routes import worker_branch

if TYPE_CHECKING:
    from .facade import Api

PLACES = ("home", "page")


def action_view(action: PluginAction) -> dict[str, Any]:
    """The ``PluginAction`` schema."""
    return {
        "id": action.id,
        "plugin_id": action.plugin,
        "title": action.title,
        "description": action.description,
        "icon": action.icon or None,
        "input": list(action.input),
        "by": list(action.by),
        "ask": action.ask,
    }


async def view_target(api: Api, session_id: str) -> prakta_sdk.ViewTarget:
    """What is known about the conversation a side view stands beside."""
    session = await api.sessions.get(session_id)
    if session["kind"] == "worker":
        parent = str(session.get("parent_session_id") or "")
        bot_id = ""
        if parent:
            with contextlib.suppress(KeyError):
                bot_id = str((await api.sessions.get(parent)).get("agent_id") or "")
        if not session.get("project_id") or not session.get("branch"):
            return prakta_sdk.ViewTarget(bot_id=bot_id, task_id=parent)
        branch = await worker_branch(api, session_id)
        machine = None
        with contextlib.suppress(KeyError, RuntimeError):
            machine = await api.machines.get(str(session.get("machine_id") or ""))
        return prakta_sdk.ViewTarget(
            bot_id=bot_id,
            task_id=parent,
            machine=machine,
            path=str(branch.get("worktree_path") or ""),
            branch=str(branch.get("name") or ""),
            base=str(branch.get("base") or ""),
        )
    place = session.get("place") or {}
    outside = place.get("kind") == "chat"
    person = ""
    if outside and not session.get("is_group"):
        person = str(place.get("chat_id") or "")
    return prakta_sdk.ViewTarget(
        bot_id=str(session.get("agent_id") or ""),
        task_id=session_id,
        channel=str(place.get("channel") or "") if outside else "",
        chat_id=str(place.get("chat_id") or "") if outside else "",
        person_id=person,
    )


async def run_owner_action(
    api: Api, action_id: str, values: Mapping[str, Any], session_id: str
) -> dict[str, Any]:
    """The owner pressed the button: nobody else is asked."""
    action = api.plugins.action(action_id)
    if "owner" not in action.by:
        raise ApiError(422, "not_for_owner", f"{action.title} 只能由 Bot 来做")
    bot_id = ""
    if session_id:
        bot_id = str((await api.sessions.get(session_id)).get("agent_id") or "")
    try:
        return await api.plugins.run_action(
            action_id, values, caller="owner", bot_id=bot_id, task_id=session_id
        )
    except InvalidSettings as exc:
        details = [{"field": key, "message": why} for key, why in exc.errors.items()]
        raise ApiError(422, "invalid_input", str(exc), details) from None
    except ActionFailed as exc:
        raise ApiError(422, "action_failed", str(exc)) from None


def _change(data: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ApiError(422, "invalid", f"{key} must be an object")
    return value


def routes(api: Api) -> list[BaseRoute]:
    async def list_views(request: Request) -> Response:
        place = query(request, "place")
        if place is not None and place not in PLACES:
            raise ApiError(400, "bad_request", f"place must be one of {', '.join(PLACES)}")
        items = await api.plugins.views(place)
        return ok({"items": [v for v in items if place or set(v["places"]) & set(PLACES)]})

    async def get_view(request: Request) -> Response:
        view_id = path(request, "viewId")
        found = next((v for v in await api.plugins.views() if v["id"] == view_id), None)
        place = next((p for p in PLACES if found and p in found["places"]), None)
        if place is None:
            raise not_found(f"view {view_id!r}")
        target = prakta_sdk.ViewTarget(place="home" if place == "home" else "page")
        return ok(await api.plugins.view_data(view_id, target))

    async def list_session_views(request: Request) -> Response:
        target = await view_target(api, path(request, "sessionId"))
        return ok({"items": await api.plugins.views("side", target=target)})

    async def get_session_view(request: Request) -> Response:
        view_id = path(request, "viewId")
        target = await view_target(api, path(request, "sessionId"))
        try:
            return ok(await api.plugins.view_data(view_id, target))
        except ValueError:
            raise not_found(f"view {view_id!r} beside this conversation") from None

    async def list_actions(request: Request) -> Response:
        return ok({"items": [action_view(a) for a in api.plugins.actions()]})

    async def run_action(request: Request) -> Response:
        owner_only(request)
        data = await body(request)
        values = _change(data, "input") or {}
        session_id = text(data, "session_id") or ""
        return ok(await run_owner_action(api, path(request, "actionId"), values, session_id))

    async def list_action_runs(request: Request) -> Response:
        return ok({"items": await api.plugins.action_runs(path(request, "sessionId"))})

    async def list_events(request: Request) -> Response:
        return ok({"items": api.plugins.events()})

    async def list_agent_plugins(request: Request) -> Response:
        agent = await api.agents.get_agent(path(request, "agentId"))
        return ok({"items": api.plugins.bot_plugins(agent.id)})

    async def update_agent_plugin(request: Request) -> Response:
        owner_only(request)
        agent = await api.agents.get_agent(path(request, "agentId"))
        plugin_id = path(request, "pluginId")
        data = await body(request)
        on = data.get("on")
        if on is not None and not isinstance(on, bool):
            raise ApiError(422, "invalid", "on must be true or false")
        await api.plugins.set_bot_plugin(
            agent.id,
            plugin_id,
            on=on,
            actions=_change(data, "actions"),
            values=_change(data, "values"),
        )
        items = api.plugins.bot_plugins(agent.id)
        return ok(next(p for p in items if p["plugin_id"] == plugin_id))

    session = "/api/sessions/{sessionId}"
    return [
        route("/api/views", list_views, "GET"),
        route("/api/views/{viewId}", get_view, "GET"),
        route(session + "/views", list_session_views, "GET"),
        route(session + "/views/{viewId}", get_session_view, "GET"),
        route(session + "/action-runs", list_action_runs, "GET"),
        route("/api/actions", list_actions, "GET"),
        route("/api/actions/{actionId}/run", run_action, "POST"),
        route("/api/events", list_events, "GET"),
        route("/api/agents/{agentId}/plugins", list_agent_plugins, "GET"),
        route("/api/agents/{agentId}/plugins/{pluginId}", update_agent_plugin, "PATCH"),
    ]
