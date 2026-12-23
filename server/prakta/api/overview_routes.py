"""Tree, overview, search and usage: the screens that span blocks."""

from __future__ import annotations

import contextlib
from datetime import date
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

from prakta.projects import ProjectError

from . import views
from .http import ApiError, ok, query, query_int, route

if TYPE_CHECKING:
    from .facade import Api


def parse_day(request: Request) -> date | None:
    value = query(request, "day")
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ApiError(400, "bad_request", "day must be YYYY-MM-DD") from None


async def with_chains(api: Api, asks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Asks with ``chain``: the actors their thing passed through."""
    chains: dict[str, list[dict[str, Any]]] = {}
    for ask in asks:
        thing_id = ask.get("thing_id")
        if not thing_id:
            continue
        if thing_id not in chains:
            chains[thing_id] = []
            with contextlib.suppress(KeyError):
                chains[thing_id] = await api.things.chain(thing_id)
        ask["chain"] = chains[thing_id]
    return asks


def _fill_session_row(row: dict[str, Any], session: dict[str, Any] | None) -> None:
    if session is None:
        return
    row["updated_at"] = session.get("updated_at")
    row["own_terminal"] = bool(session.get("own_terminal"))
    row["trigger"] = session.get("trigger")


async def tree(api: Api) -> dict[str, Any]:
    out = await api.sessions.tree()
    sessions = {s["id"]: s for s in await api.sessions.list_sessions(include_old=True)}
    model = await views.default_model(api)
    for agent in out["agents"]:
        agent["agent"]["model"] = agent["agent"].get("model") or model
        agent["agent"]["effort"] = agent["agent"].get("effort") or api.models.default_effort
        for row in [*agent["sessions"], *(agent.get("worker_sessions") or [])]:
            _fill_session_row(row, sessions.get(row["id"]))
    for project in out["projects"]:
        facts: dict[str, Any] = {}
        with contextlib.suppress(ProjectError, KeyError, NotImplementedError):
            facts = {
                b["id"]: b.get("last_active_at")
                for b in await api.projects.list_branches(project["project"]["id"])
            }
        for branch in project["branches"]:
            session = branch.get("session")
            if session:
                _fill_session_row(session, sessions.get(session["id"]))
            branch["last_active_at"] = facts.get(branch["id"]) or (session or {}).get("updated_at")
    return out


async def overview(api: Api, day: date | None) -> dict[str, Any]:
    out = await api.sessions.overview(day)
    out["open_asks"] = await with_chains(api, out["open_asks"])
    return out


async def search(api: Api, q: str, limit: int) -> dict[str, Any]:
    found = await api.sessions.search(q, limit) if q.strip() else []
    return {
        "items": [
            {
                "id": s["id"],
                "title": s["title"],
                "subtitle": s["actor"].get("name"),
                "state": s["status"],
            }
            for s in found
        ]
    }


async def usage(api: Api, days: int, day: date | None) -> dict[str, Any]:
    report = await api.usage.report(days=days, day=day)
    agents = await views.agent_infos(api)
    workers = await views.worker_names(api)
    icons = await views.worker_icons(api)

    def actor(kind: str, actor_id: str) -> dict[str, Any]:
        if kind == "agent":
            return views.agent_actor(agents.get(actor_id), actor_id)
        if kind == "worker":
            return {"kind": "worker", "id": actor_id, "name": workers.get(actor_id, actor_id),
                    "icon": icons.get(actor_id, actor_id)}  # fmt: skip
        return dict(views.SYSTEM_ACTOR)

    things: list[dict[str, Any]] = []
    for item in report.today_by_thing:
        label = item.session_id
        if item.thing_id:
            with contextlib.suppress(KeyError):
                label = (await api.things.get(item.thing_id))["title"] or label
        elif item.session_id:
            with contextlib.suppress(KeyError):
                label = (await api.sessions.get(item.session_id))["title"] or label
        things.append(
            {
                "label": label or "其他",
                "session_id": item.session_id or None,
                "thing_id": item.thing_id or None,
                "tokens": item.tokens,
                "wan": round(item.tokens / 10_000),
            }
        )
    return {
        "unit": "tokens",
        "by_day": [
            {"date": d.day.isoformat(), "tokens": d.tokens, "wan": round(d.tokens / 10_000)}
            for d in report.by_day
        ],
        "today_by_agent": [
            {"actor": actor(a.kind, a.id), "tokens": a.tokens, "wan": round(a.tokens / 10_000)}
            for a in report.today_by_actor
        ],
        "today_by_model": [
            {
                "model": m.model or "unknown",
                "used_by_label": "、".join(
                    [agents[a].name if a in agents else a for a in m.agents]
                    + [workers.get(w, w) for w in m.workers]
                ),
                "tokens": m.tokens,
                "wan": round(m.tokens / 10_000),
            }
            for m in report.today_by_model
        ],
        "today_by_thing": things,
        "today_rest_tokens": report.today_rest_tokens,
        "week_total_tokens": report.range_total_tokens,
    }


def routes(api: Api) -> list[BaseRoute]:
    async def get_tree(request: Request) -> Response:
        return ok(await tree(api))

    async def get_overview(request: Request) -> Response:
        return ok(await overview(api, parse_day(request)))

    async def get_search(request: Request) -> Response:
        q = request.query_params.get("q") or ""
        return ok(await search(api, q, query_int(request, "limit", 40, low=1, high=100)))

    async def get_usage(request: Request) -> Response:
        days = query_int(request, "days", 7, low=1, high=366)
        return ok(await usage(api, days, parse_day(request)))

    return [
        route("/api/tree", get_tree, "GET"),
        route("/api/overview", get_overview, "GET"),
        route("/api/search", get_search, "GET"),
        route("/api/usage", get_usage, "GET"),
    ]
