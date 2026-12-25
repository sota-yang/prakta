"""The ``api`` block: the Starlette HTTP + WebSocket surface.

Owns the ``/api`` routes of ``schemas/api.yaml`` and mounts the endpoints
other blocks provide: the auth routes and guard, the ``/api/live`` socket,
the machine daemon socket and the built web shell. Handlers parse the
request, call facades and map their values onto the contract; refusals map
to error bodies in :mod:`prakta.api.http`.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import BaseRoute, WebSocketRoute

from prakta import Facade
from prakta.agents import Agents
from prakta.asks import Asks
from prakta.auth import Auth
from prakta.chats import Chats
from prakta.config import Config
from prakta.db import Database
from prakta.live import Live
from prakta.machines import WS_PATH, Machines
from prakta.memories import Memories
from prakta.models import Models
from prakta.noeta_host import NoetaHost
from prakta.ops import Ops
from prakta.outputs import Outputs
from prakta.plugins import Plugins
from prakta.projects import Projects
from prakta.routing import FALLBACK_AGENT, Routing
from prakta.schedules import Schedules
from prakta.sessions import Sessions
from prakta.setup import Setup
from prakta.tasks import Tasks
from prakta.things import Things
from prakta.usage import Usage
from prakta.workers import Workers

from . import (
    actions_routes,
    agents_routes,
    asks_routes,
    chats_routes,
    machines_routes,
    memories_routes,
    outputs_routes,
    overview_routes,
    pictures_routes,
    plugins_routes,
    projects_routes,
    sessions_routes,
    settings_routes,
    setup_routes,
    skills_routes,
    store,
    tasks_routes,
    web,
)

log = logging.getLogger("prakta.api")

PLUGINS_TOPIC = "plugins"


class Api(Facade):
    """Assembles the HTTP/WS application from the block facades.

    This is the top of the dependency graph: no block depends on ``api``.
    Its own state is the shell preferences in ``prakta.api_settings``.
    """

    dependencies = (
        Database,
        Auth,
        Sessions,
        Tasks,
        Outputs,
        Workers,
        Projects,
        Machines,
        Agents,
        Routing,
        Asks,
        Things,
        Schedules,
        Setup,
        Usage,
        Models,
        Plugins,
        Live,
        NoetaHost,
        Ops,
    )

    def __init__(
        self,
        *,
        database: Database,
        auth: Auth,
        sessions: Sessions,
        tasks: Tasks,
        outputs: Outputs,
        memories: Memories,
        chats: Chats,
        workers: Workers,
        projects: Projects,
        machines: Machines,
        agents: Agents,
        routing: Routing,
        asks: Asks,
        things: Things,
        schedules: Schedules,
        setup: Setup,
        usage: Usage,
        models: Models,
        plugins: Plugins,
        live: Live,
        noeta_host: NoetaHost,
        ops: Ops,
        config: Config | None = None,
    ) -> None:
        self.db = database
        self.config = config or Config.from_env()
        self.auth = auth
        self.sessions = sessions
        self.tasks = tasks
        self.outputs = outputs
        self.memories = memories
        self.chats = chats
        self.workers = workers
        self.projects = projects
        self.machines = machines
        self.agents = agents
        self.routing = routing
        self.asks = asks
        self.things = things
        self.schedules = schedules
        self.setup = setup
        self.usage = usage
        self.models = models
        self.plugins = plugins
        self.live = live
        self.noeta_host = noeta_host
        self.ops = ops
        plugins.on_change(self._plugins_changed)

    async def start(self) -> None:
        """Apply the stored fallback agent to routing (general settings) and
        register the API-shaped live snapshots (the blocks register their
        raw ones first; these override them with the contract projections)."""
        fallback = await store.get(self.db, store.FALLBACK_AGENT)
        if isinstance(fallback, str) and fallback:
            self.routing.fallback_agent = fallback
        self._register_snapshots()

    async def set_fallback_agent(self, agent_id: str) -> None:
        """Who gets what no rule gives to a Bot; empty for the main one."""
        await store.put(self.db, store.FALLBACK_AGENT, agent_id)
        self.routing.fallback_agent = agent_id or FALLBACK_AGENT

    async def give_up_agent(self, agent_id: str) -> None:
        """An agent is about to be deleted, and with it its place as the
        fallback one."""
        if self.routing.fallback_agent == agent_id:
            await self.set_fallback_agent("")

    def _register_snapshots(self) -> None:
        async def tree_snapshot(_topic: str) -> dict[str, Any]:
            return await overview_routes.tree(self)

        async def overview_snapshot(_topic: str) -> dict[str, Any]:
            return await overview_routes.overview(self, None)

        async def asks_snapshot(_topic: str) -> list[dict[str, Any]]:
            asks = await self.asks.list_open()
            return await overview_routes.with_chains(self, asks)

        async def session_snapshot(topic: str) -> dict[str, Any] | None:
            session_id = topic.split(":", 1)[1] if ":" in topic else ""
            try:
                session = await sessions_routes.session_view(self, session_id)
            except KeyError:
                # A null snapshot is the protocol's missing-topic answer: the
                # shell refetches over HTTP and shows its not-found state.
                return None
            entries = await sessions_routes.timeline(self, session_id)
            return {"session": session, "items": entries, "next_cursor": None}

        async def sessions_snapshot(_topic: str) -> dict[str, Any]:
            listed = await self.sessions.list_sessions()
            return {"items": await sessions_routes.with_models(self, listed)}

        async def thing_snapshot(topic: str) -> dict[str, Any]:
            thing_id = topic.split(":", 1)[1] if ":" in topic else ""
            # A plain chat with no derived thing uses its session id as the
            # synthetic thing id (see Things.session_trace); there is no thing
            # row, so answer with an empty trace instead of raising (which the
            # live layer would log as a traceback on every subscribe).
            try:
                return await self.things.trace(thing_id)
            except KeyError:
                return {"thing_id": thing_id, "lanes": [], "steps": []}

        async def completed(session: dict[str, Any]) -> dict[str, Any]:
            return (await sessions_routes.with_models(self, [session]))[0]

        self.sessions.complete_with(completed)
        self.live.register_snapshot("tree", tree_snapshot)
        self.live.register_snapshot("overview", overview_snapshot)
        self.live.register_snapshot("asks", asks_snapshot)
        self.live.register_snapshot("session", session_snapshot)
        self.live.register_snapshot("sessions", sessions_snapshot)
        self.live.register_snapshot("thing", thing_snapshot)

    def routes(self) -> list[BaseRoute]:
        """Every route: contract operations, the sockets, then the web shell."""
        return [
            *self.auth.routes(),
            WebSocketRoute("/api/live", self.live.websocket),
            WebSocketRoute(WS_PATH, self.machines.websocket_endpoint),
            *overview_routes.routes(self),
            *agents_routes.routes(self),
            *skills_routes.routes(self),
            *machines_routes.routes(self),
            *projects_routes.routes(self),
            *sessions_routes.routes(self),
            *tasks_routes.routes(self),
            *outputs_routes.routes(self),
            *pictures_routes.routes(self),
            *memories_routes.routes(self),
            *chats_routes.routes(self),
            *asks_routes.routes(self),
            *plugins_routes.routes(self),
            *actions_routes.routes(self),
            *setup_routes.routes(self),
            *settings_routes.routes(self),
            *web.routes(),
        ]

    def create_app(self, *, lifespan: Callable[[Starlette], Any] | None = None) -> Starlette:
        """The Starlette application: routes behind the auth guard. The
        daemon socket authenticates itself with its join token."""

        @contextlib.asynccontextmanager
        async def run(app: Starlette) -> AsyncIterator[None]:
            if lifespan is None:
                yield
                return
            async with lifespan(app):
                await self.start()
                yield

        return Starlette(
            routes=self.routes(),
            middleware=[
                Middleware(web.SecurityHeaders),
                self.auth.middleware(open_paths=(WS_PATH,)),
            ],
            exception_handlers=web.exception_handlers(),
            lifespan=run,
        )

    async def _plugins_changed(self) -> None:
        try:
            items = await self.plugins.list_installed()
            await self.live.publish_now(PLUGINS_TOPIC, "upsert", {"items": items})
        except Exception:
            log.exception("api: publishing the plugin list failed")
