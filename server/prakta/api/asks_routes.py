"""Asks, things, channels, bindings, people and schedules."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from . import views
from .http import ApiError, body, created, no_content, ok, owner_only, path, query, route, text
from .overview_routes import with_chains
from .sessions_routes import session_view

if TYPE_CHECKING:
    from .facade import Api

ASK_STATES = ("open", "answered")
WEB_CHANNEL = "web"


def _reply(data: dict[str, Any]) -> tuple[int | None, str]:
    picked = data.get("option_index")
    reply = data.get("text")
    if picked is not None and (not isinstance(picked, int) or isinstance(picked, bool)):
        raise ApiError(400, "bad_request", "option_index must be an integer")
    if reply is not None and not isinstance(reply, str):
        raise ApiError(400, "bad_request", "text must be a string")
    if picked is None and not (reply or "").strip():
        raise ApiError(400, "bad_request", "give option_index or text")
    return picked, reply or ""


async def answer(api: Api, ask_id: str, data: dict[str, Any]) -> dict[str, Any]:
    picked, reply = _reply(data)
    current = await api.asks.get(ask_id)
    if current["state"] != "open":
        raise ApiError(409, "answered", "the ask is already answered")
    try:
        ask = await api.asks.answer(ask_id, reply, picked_index=picked)
    except ValueError as exc:
        raise ApiError(422, "invalid", str(exc)) from None
    session_id = ask["session_id"]
    sessions = []
    entries: list[dict[str, Any]] = []
    with contextlib.suppress(KeyError):
        sessions.append(await session_view(api, session_id))
        page = await api.sessions.entry_page(session_id, limit=20)
        entries = [{**e, "session_id": session_id} for e in page["items"]]
    thing = None
    if ask.get("thing_id"):
        with contextlib.suppress(KeyError):
            thing = await api.things.get(ask["thing_id"])
    return {"ask": ask, "entries": entries, "sessions": sessions, "thing": thing}


async def _worker_session(api: Api, session_id: str) -> dict[str, Any]:
    session = await api.sessions.get(session_id)
    if session["kind"] != "worker":
        raise ApiError(422, "invalid", f"{session_id} is not a worker session")
    return session


async def channels(api: Api) -> list[dict[str, Any]]:
    active = set(await api.routing.active_channels())
    titles = {c.name: getattr(c.channel, "title", "") for c in await api.plugins.channels()}
    found = {
        WEB_CHANNEL: {
            "id": WEB_CHANNEL,
            "label": "网页",
            "name": "web",
            "account": None,
            "fallback_agent_applies": True,
            "enabled": True,
        }
    }
    for plugin in await api.plugins.list_installed(kind="channel"):
        for channel in plugin.get("channels") or [plugin["id"]]:
            # Of two that name the same one, that of the plugin that runs.
            if channel in found and not plugin["loaded"]:
                continue
            found[channel] = {
                "id": channel,
                "label": titles.get(channel) or plugin["name"],
                "name": channel,
                "account": None,
                "plugin_id": plugin["id"],
                "fallback_agent_applies": True,
                "enabled": bool(plugin["enabled"]) and channel in active,
            }
    return list(found.values())


async def people(api: Api) -> list[dict[str, Any]]:
    """People the owner allowlisted in bindings (the only people Prakta
    keeps a list of)."""
    found: dict[str, dict[str, Any]] = {}
    for binding in await api.routing.list_bindings():
        for person in binding.get("allowlist") or []:
            row = found.setdefault(
                str(person),
                {
                    "id": str(person),
                    "display_name": str(person),
                    "channels": [],
                    "allowlisted": True,
                },
            )
            if binding["channel"] not in row["channels"]:
                row["channels"].append(binding["channel"])
    return list(found.values())


def routes(api: Api) -> list[BaseRoute]:
    async def list_asks(request: Request) -> Response:
        state = query(request, "state") or "open"
        if state not in ASK_STATES:
            raise ApiError(400, "bad_request", "state must be open or answered")
        asks = await api.asks.list_asks(
            state=state,
            session_id=query(request, "session_id"),
            thing_id=query(request, "thing_id"),
        )
        return ok({"items": await with_chains(api, asks)})

    async def get_ask(request: Request) -> Response:
        ask = await api.asks.get(path(request, "askId"))
        return ok((await with_chains(api, [ask]))[0])

    async def update_ask(request: Request) -> Response:
        draft = text(await body(request), "draft", required=True) or ""
        try:
            return ok(await api.asks.update_draft(path(request, "askId"), draft))
        except ValueError as exc:
            raise ApiError(409, "answered", str(exc)) from None

    async def answer_ask(request: Request) -> Response:
        ask_id = path(request, "askId")
        if (await api.asks.raw(ask_id))["source"] == "action":
            owner_only(request)
        return ok(await answer(api, ask_id, await body(request)))

    async def session_asks(request: Request) -> Response:
        session = await _worker_session(api, path(request, "sessionId"))
        return ok({"items": await api.asks.of_worker(session["id"])})

    async def answer_session(request: Request) -> Response:
        session = await _worker_session(api, path(request, "sessionId"))
        data = await body(request)
        picked, reply = _reply(data)
        try:
            answered = await api.asks.answer_worker(
                session["id"], reply, picked_index=picked, ask_id=text(data, "ask_id") or ""
            )
        except LookupError as exc:
            raise ApiError(409, "not_waiting", str(exc)) from None
        return ok({"ask": answered, "session": await session_view(api, session["id"])})

    async def list_things(request: Request) -> Response:
        return ok({"items": await api.things.list_things()})

    async def get_thing(request: Request) -> Response:
        return ok(await api.things.get(path(request, "thingId")))

    async def thing_trace(request: Request) -> Response:
        thing_id = path(request, "thingId")
        await api.things.get(thing_id)
        return ok(await api.things.trace(thing_id))

    async def list_channels(request: Request) -> Response:
        return ok({"items": await channels(api)})

    async def list_bindings(request: Request) -> Response:
        bindings = await api.routing.list_bindings(
            channel=query(request, "channel"), agent_id=query(request, "agent_id")
        )
        return ok({"items": bindings})

    async def list_unbound_chats(request: Request) -> Response:
        return ok({"items": await api.routing.unbound_chats()})

    async def create_binding(request: Request) -> Response:
        return created(await api.routing.create_binding(await body(request)))

    async def update_binding(request: Request) -> Response:
        binding = await api.routing.update_binding(path(request, "bindingId"), await body(request))
        return ok(binding)

    async def delete_binding(request: Request) -> Response:
        await api.routing.delete_binding(path(request, "bindingId"))
        return no_content()

    async def list_people(request: Request) -> Response:
        return ok({"items": await people(api)})

    async def list_schedules(request: Request) -> Response:
        infos = await views.agent_infos(api)
        listed = await api.schedules.list_schedules(agent_id=query(request, "agent_id"))
        return ok({"items": [await views.schedule_view(s, infos) for s in listed]})

    async def create_schedule(request: Request) -> Response:
        schedule = await api.schedules.create(await body(request))
        return created(await views.schedule_view(schedule, await views.agent_infos(api)))

    async def update_schedule(request: Request) -> Response:
        schedule = await api.schedules.update(path(request, "scheduleId"), await body(request))
        return ok(await views.schedule_view(schedule, await views.agent_infos(api)))

    async def delete_schedule(request: Request) -> Response:
        await api.schedules.delete(path(request, "scheduleId"))
        return no_content()

    return [
        route("/api/asks", list_asks, "GET"),
        route("/api/asks/{askId}", get_ask, "GET"),
        route("/api/asks/{askId}", update_ask, "PATCH"),
        route("/api/asks/{askId}/answer", answer_ask, "POST"),
        route("/api/sessions/{sessionId}/asks", session_asks, "GET"),
        route("/api/sessions/{sessionId}/answer", answer_session, "POST"),
        route("/api/things", list_things, "GET"),
        route("/api/things/{thingId}", get_thing, "GET"),
        route("/api/things/{thingId}/trace", thing_trace, "GET"),
        route("/api/channels", list_channels, "GET"),
        route("/api/bindings", list_bindings, "GET"),
        route("/api/bindings", create_binding, "POST"),
        route("/api/bindings/unbound", list_unbound_chats, "GET"),
        route("/api/bindings/{bindingId}", update_binding, "PATCH"),
        route("/api/bindings/{bindingId}", delete_binding, "DELETE"),
        route("/api/people", list_people, "GET"),
        route("/api/schedules", list_schedules, "GET"),
        route("/api/schedules", create_schedule, "POST"),
        route("/api/schedules/{scheduleId}", update_schedule, "PATCH"),
        route("/api/schedules/{scheduleId}", delete_schedule, "DELETE"),
    ]
