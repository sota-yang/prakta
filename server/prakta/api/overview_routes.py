"""Tree, overview, search, cards and usage: the screens that span blocks."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import date
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

import prakta_sdk
from prakta.projects import ProjectError

from . import views
from .http import ApiError, ok, query, query_int, route

if TYPE_CHECKING:
    from .facade import Api

SETTINGS_PAGES = (
    ("general", "通用"),
    ("models", "模型来源"),
    ("machines", "机器"),
    ("appearance", "外观"),
    ("skills", "技能"),
    ("about", "关于"),
)
ACTIONS = (
    ("new-session", "新的", "plus"),
    ("open-overview", "首页", "home"),
    ("open-settings", "设置", "settings"),
    ("open-plugins", "插件", "plugin"),
)


def parse_day(request: Request) -> date | None:
    value = query(request, "day")
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ApiError(400, "bad_request", "day must be YYYY-MM-DD") from None


def _wan(tokens: int) -> str:
    return f"{round(tokens / 10_000)} 万"


async def builtin_cards(api: Api) -> list[dict[str, Any]]:
    """The overview's own cards: today's tokens by model and today's
    conversations by actor."""
    report = await usage(api, 1, None)
    usage_rows = [
        {
            "text": m["model"],
            "sub": m["used_by_label"] or None,
            "aside": _wan(m["tokens"]),
            "value": m["tokens"],
        }
        for m in report["today_by_model"]
    ]
    overview = await api.sessions.overview()
    conv_rows = [
        {
            "text": c["actor"].get("name") or c["actor"]["id"],
            "sub": c.get("sub"),
            "aside": str(c["count"]),
            "value": c["count"],
        }
        for c in overview["conversations_today"]
    ]
    return [
        {
            "descriptor": {"id": "usage", "title": "用量", "kind": "metric"},
            "data": {"type": "rows", "rows": [views.drop_none(r, "sub") for r in usage_rows]},
        },
        {
            "descriptor": {"id": "conv", "title": "对话", "kind": "metric"},
            "data": {"type": "rows", "rows": [views.drop_none(r, "sub") for r in conv_rows]},
        },
    ]


async def cards(api: Api) -> list[dict[str, Any]]:
    """The built-in cards, then every view plugins show on the start page."""
    target = prakta_sdk.ViewTarget(place="home")
    shown = await api.plugins.views("home")
    data = await asyncio.gather(*(api.plugins.view_data(v["id"], target) for v in shown))
    out = [
        {
            "descriptor": {
                **{k: v[k] for k in ("id", "title", "icon", "plugin_id", "plugin_name")},
                "kind": "plugin",
            },
            "data": v["data"],
        }
        for v in data
    ]
    return [*await builtin_cards(api), *out]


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


def _matches(needle: str, *parts: Any) -> bool:
    return not needle or needle in " ".join(str(p) for p in parts if p).lower()


async def search(api: Api, q: str, limit: int) -> dict[str, Any]:
    needle = q.strip().lower()
    groups: list[dict[str, Any]] = []

    def group(kind: str, label: str, items: list[dict[str, Any]]) -> None:
        if items:
            groups.append({"kind": kind, "label": label, "items": items[:limit]})

    asks = await api.asks.list_open()
    group(
        "ask",
        "等你",
        [
            {"id": a["id"], "title": a.get("title") or a["question"], "subtitle": a["question"],
             "icon": "ask", "state": a["state"], "action": f"ask:{a['id']}"}
            for a in asks
            if _matches(needle, a.get("title"), a["question"])
        ],
    )  # fmt: skip
    sessions = await api.sessions.search(q, limit) if needle else []
    group(
        "session",
        "对话",
        [
            {"id": s["id"], "title": s["title"], "subtitle": s["actor"].get("name"),
             "icon": s["actor"].get("icon"), "state": s["status"], "action": f"session:{s['id']}"}
            for s in sessions
        ],
    )  # fmt: skip
    agents = await api.agents.list_agents()
    group(
        "agent",
        "Bot",
        [
            {"id": a.id, "title": a.name, "subtitle": a.description or None,
             "action": f"agent:{a.id}"}
            for a in agents
            if _matches(needle, a.id, a.name, a.description)
        ],
    )  # fmt: skip
    workers = await views.workers(api)
    group(
        "worker",
        "Worker",
        [
            {
                "id": w["id"],
                "title": w["name"],
                "icon": w.get("icon"),
                "action": f"worker:{w['id']}",
            }
            for w in workers
            if _matches(needle, w["id"], w["name"])
        ],
    )
    plugins = await api.plugins.list_installed(q=needle or None)
    group(
        "plugin",
        "插件",
        [
            {"id": p["id"], "title": p["name"], "subtitle": p.get("desc") or None,
             "icon": p.get("icon") or None, "action": f"plugin:{p['id']}"}
            for p in plugins
        ],
    )  # fmt: skip
    entries = await api.plugins.list_market_entries(q=needle or None) if needle else []
    group(
        "market",
        "插件市场",
        [
            {"id": e["id"], "title": e["name"], "subtitle": e.get("desc") or None,
             "icon": e.get("icon") or None, "action": f"market:{e['id']}"}
            for e in entries
        ],
    )  # fmt: skip
    group(
        "settings",
        "设置",
        [
            {"id": key, "title": label, "action": f"settings:{key}"}
            for key, label in SETTINGS_PAGES
            if _matches(needle, key, label)
        ],
    )
    group(
        "action",
        "操作",
        [
            {"id": key, "title": label, "icon": icon, "action": key}
            for key, label, icon in ACTIONS
            if _matches(needle, key, label)
        ],
    )
    return {"query": q, "groups": groups}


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

    async def list_cards(request: Request) -> Response:
        return ok({"items": await cards(api)})

    async def get_usage(request: Request) -> Response:
        days = query_int(request, "days", 7, low=1, high=366)
        return ok(await usage(api, days, parse_day(request)))

    return [
        route("/api/tree", get_tree, "GET"),
        route("/api/overview", get_overview, "GET"),
        route("/api/search", get_search, "GET"),
        route("/api/cards", list_cards, "GET"),
        route("/api/usage", get_usage, "GET"),
    ]
