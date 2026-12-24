"""Composition root: construct every block facade in dependency order.

This is the only module that knows the whole graph. Block facades declare
their hard constructor dependencies as ``dependencies`` (an acyclic graph
enforced by ``tests/arch/test_facade_graph.py``); runtime seams that would
otherwise form a cycle are installed here with explicit ``register_*`` calls:

* worker/project/schedule control verbs live in the ``prakta`` CLI (taught by
  the ``prakta-cli`` skill); workers hand reports back through
  routing/things/asks, so no worker noeta extension is registered;
* agents commit what an agent changed on disk when its turn ends -> register
  ``agents.on_turn_end`` as noeta_host's turn-end hook;
* channel plugins call ``prakta_sdk.inbound`` -> install routing as the SDK
  ChannelHost;
* plugins hand their noeta extensions and channels to noeta_host in
  ``plugins.start()``, which runs before the host starts; schedules listens
  to plugin changes to keep plugin job schedules in step;
* the live socket's ``terminal:<session id>`` topics open a PTY through the
  machines block in the branch worktree a session works in -> register the
  machines terminal relay, with a resolver over sessions/projects, on live.

The contract phase implements construction and migration; individual block
``start()`` bodies are filled by their build tasks.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from starlette.applications import Starlette

import prakta_sdk
from prakta.agents import AgentFileChangeGate, Agents
from prakta.api import Api
from prakta.asks import FILE_CHANGE, Asks
from prakta.auth import Auth
from prakta.chats import Chats
from prakta.config import Config
from prakta.db import Database
from prakta.live import Live
from prakta.machines import Machines, TerminalPlace
from prakta.memories import Memories
from prakta.models import Models, Source
from prakta.noeta_host import NoetaHost, Reach
from prakta.ops import Ops, OpsToolsExtension
from prakta.outputs import Outputs
from prakta.plugins import RUN_ACTION, PluginActions, Plugins
from prakta.projects import Projects
from prakta.routing import Routing
from prakta.schedules import Schedules
from prakta.sessions import Sessions
from prakta.setup import Setup, SetupExtension
from prakta.tasks import OPEN_TASK, Tasks, TaskTools
from prakta.things import Things
from prakta.usage import Usage
from prakta.workers import MERGE_ACTION, START_ACTION, Workers

log = logging.getLogger("prakta.app")


@dataclass(slots=True)
class Container:
    """All constructed facades plus the API application."""

    db: Database
    auth: Auth
    models: Models
    live: Live
    agents: Agents
    machines: Machines
    projects: Projects
    sessions: Sessions
    things: Things
    tasks: Tasks
    outputs: Outputs
    memories: Memories
    chats: Chats
    asks: Asks
    routing: Routing
    schedules: Schedules
    setup: Setup
    usage: Usage
    plugins: Plugins
    noeta_host: NoetaHost
    workers: Workers
    ops: Ops
    api: Api
    channel_senders: ChannelSenders

    async def start(self) -> None:
        """Open the pool, migrate and start blocks in dependency order.

        The order is load-bearing: plugins register their noeta extensions
        and channels before the host builds its agents; agents are laid out
        before the host loads their specs; channel senders register with
        routing before schedules/workers/asks/sessions start delivering.
        """
        await self.db.open()
        await self.db.migrate()
        await self.auth.initialize()
        await self.usage.load_timezone()
        await self.ops.load_settings()
        self.noeta_host.protect(await self.ops.backup_dir())
        await self.live.start()
        # The daemon hub is the ASGI WebSocket endpoint; its connection table
        # is served by the API app, so there is no background loop to start.
        await self.plugins.start()
        # Most models come from plugins.
        await self.models.start()
        # Channel plugins run under the host (plugins.start queued their
        # noeta channels); routing needs their senders before the host
        # launches the channel tasks.
        await self.channel_senders.sync()
        # The shared skills directories are part of the first agent build.
        self.noeta_host.set_plugin_skill_dirs(self.plugins.plugin_skill_dirs())
        self.noeta_host.set_plugin_mcp_servers(await self.plugins.mcp_servers())
        await self.agents.load_records()
        await self.agents.initialize()
        await self.agents.seed_builtin()
        specs = await self.agents.specs()
        try:
            default_model = await self.models.default_model()
        except LookupError:
            # No model configured yet: the host still builds and serves; the
            # first model call reports the missing catalog error.
            default_model = None
        # Outsider conversations are known before the host resumes any task.
        await self.routing.start()
        await self.noeta_host.start(
            agents=specs,
            provider=self.models.provider_for,
            default_model=default_model,
            default_effort=self.models.default_effort,
        )
        self.schedules.timezone = self.usage.timezone_name or self.schedules.timezone
        await self.schedules.start()
        await self.schedules.seed_builtin(await self.noeta_host.agent_ids())
        await self.workers.open()
        await self.asks.start()
        await self.sessions.start()
        await self.tasks.start()
        await self.chats.start()
        await self.api.start()

    async def stop(self) -> None:
        """Shut blocks down in reverse start order; every step is best effort
        so the pool and the SDK seam are always released."""
        try:
            for step in (
                self.chats.stop,
                self.tasks.stop,
                self.sessions.stop,
                self.asks.stop,
                self.workers.shutdown,
                self.schedules.stop,
                self.things.stop,
                self.noeta_host.stop,
                self.machines.stop,
                self.live.stop,
                self.models.stop,
            ):
                with contextlib.suppress(Exception):  # shutdown must reach the pool
                    await step()
        finally:
            prakta_sdk.set_host(None)
            await self.db.close()


class ChannelSenders:
    """Keeps routing's senders in step with the active plugin channels: a
    channel a plugin newly brings (enabled, or remade by a settings reload)
    gets its sender; one whose plugin went away loses it. A sender
    registered any other way (the web channel, a test double) is left alone."""

    def __init__(self, plugins: Plugins, routing: Routing) -> None:
        self.plugins = plugins
        self.routing = routing
        #: Channel name -> the plugin channel object whose sender routing holds.
        self._synced: dict[str, Any] = {}

    async def sync(self) -> None:
        current = {c.name: c for c in await self.plugins.channels()}
        for name in [n for n in self._synced if n not in current]:
            del self._synced[name]
            await self.routing.unregister_channel(name)
        for name, item in current.items():
            if self._synced.get(name) is item.channel:
                continue
            self._synced[name] = item.channel
            await self.routing.register_channel(name, item.channel, plugin=item.plugin)


def build_container(dsn: str | None = None, config: Config | None = None) -> Container:
    """Construct the facade graph. No connections are opened here."""
    config = config or Config.from_env()
    db = Database(dsn or config.database_url)

    auth = Auth(db, secrets_path=config.secrets_path)
    live = Live(db)
    models = Models(db)
    machines = Machines(db, live)
    noeta_host = NoetaHost(db, models)
    plugins = Plugins(db, auth, noeta_host, data_dir=config.data_dir)
    agents = Agents(db, noeta_host)
    projects = Projects(db, machines, live, data_dir=config.data_dir)
    things = Things(db, live)
    routing = Routing(db, noeta_host, agents, plugins, things, live)
    memories = Memories(db, noeta_host, agents, routing, live)
    usage = Usage(db)
    workers = Workers(
        db, machines, projects, plugins, things, live, routing, usage, data_dir=config.data_dir
    )
    asks = Asks(db, noeta_host, workers, routing, live, things)
    chats = Chats(db, live, routing, models, asks, memories, usage)
    outputs = Outputs(db, live, routing, workers, projects, plugins)
    sessions = Sessions(
        db,
        noeta_host,
        workers,
        agents,
        projects,
        things,
        asks,
        routing,
        usage,
        live,
        plugins,
        outputs,
    )
    tasks = Tasks(db, live, routing, things, sessions, outputs, projects)
    schedules = Schedules(db, routing, plugins, tasks, live=live)
    setup = Setup(db, live, agents, plugins, things, routing, schedules, asks)
    ops = Ops(db, auth, config=config)

    # Runtime seams: noeta loads the agent-tool extensions owned by blocks
    # that themselves depend on noeta_host; channel plugins reach routing
    # through the SDK host; plugin contexts resolve the main machine. The
    # worker/project/schedule control verbs live in the `prakta` CLI and are
    # taught by the prakta-cli skill; they are no longer in-process tools.
    noeta_host.register_extension(routing.agent_tools_extension)
    noeta_host.register_extension(asks.agent_tools_extension)
    noeta_host.register_turn_end(agents.on_turn_end)
    # After the agents block has the files the Bot changed.
    noeta_host.register_turn_end(setup.on_turn_end)
    noeta_host.register_extension(SetupExtension)

    async def _no_longer_fallback(agent_id: str) -> None:
        # Before the others: they hand over to the fallback agent.
        await api.give_up_agent(agent_id)

    for give_up in (
        _no_longer_fallback,
        tasks.give_up_agent,
        routing.give_up_agent,
        schedules.give_up_agent,
        memories.give_up_agent,
        chats.give_up_agent,
        plugins.grants.forget,
    ):
        agents.register_delete(give_up)
    agents.register_copy(plugins.grants.copy)
    noeta_host.register_reach(Reach(uses=plugins.grants.uses, skills_off=plugins.grants.skills_off))

    # Approval asks, a cycle break: agents and workers ask the asks block to
    # record an action ask (asks must not depend on agents, and depends on
    # workers), and the asks block applies an approved action back through
    # the block that owns it.
    agents.register_file_change_requester(asks.create_agent_file_change_ask)
    asks.clock = lambda: datetime.now(usage.tz)
    asks.check_fields = plugins.field_keys

    async def _apply_file_change(spec: dict[str, Any]) -> None:
        path = str(spec.get("path") or "")
        await agents.write_file(
            path,
            str(spec.get("content") or ""),
            author=str(spec.get("agent_id") or ""),
            message=f"Apply approved change {path}",
        )

    asks.register_action_applier(FILE_CHANGE, _apply_file_change)
    workers.register_approval_requester(asks.create_action_ask)
    asks.register_action_applier(START_ACTION, workers.apply_start)
    asks.register_action_applier(MERGE_ACTION, workers.apply_merge)
    machines.add_connect_listener(workers.on_machine_connected)
    routing.register_callback_handler(asks.handle_callback)
    projects.register_branch_deleted_listener(workers.detach_branch)
    projects.register_project_deleted_listener(workers.detach_project)
    projects.register_deletion_guard(workers.guard_deletion)

    async def _session_of_task(task_id: str) -> str:
        try:
            return str((await routing.conversation(task_id))["id"])
        except (KeyError, LookupError):
            return ""

    noeta_host.register_extension(
        lambda: AgentFileChangeGate(
            agents, noeta_host.is_outsider, noeta_host.agent_of, _session_of_task
        )
    )
    plugin_actions = PluginActions(
        plugins,
        asks.create_action_ask,
        is_outsider=noeta_host.is_outsider,
        agent_of=noeta_host.agent_of,
        session_of=_session_of_task,
    )
    noeta_host.register_extension(lambda: plugin_actions)
    asks.register_action_applier(RUN_ACTION, plugin_actions.apply)
    task_tools = TaskTools(
        asks.create_action_ask, is_outsider=noeta_host.is_outsider, session_of=_session_of_task
    )
    noeta_host.register_extension(lambda: task_tools)
    asks.register_action_applier(OPEN_TASK, tasks.open_approved)
    # Decision 15: the self-upgrade agent tool appears only once enabled.
    noeta_host.register_extension(lambda: OpsToolsExtension(ops, routing.is_outsider))

    async def _record_model_use(use: Any) -> None:
        session_id = ""
        thing_id = ""
        try:
            session_id = str((await routing.conversation(use.root_id))["id"])
        except (KeyError, LookupError):
            session_id = ""
        if session_id:
            try:
                thing_id = await things.thing_for(session_id, "conversation")
            except (KeyError, LookupError):
                thing_id = ""
        await usage.record_model_reply(
            agent_id=use.agent_id,
            model=use.model,
            usage=use.usage,
            session_id=session_id,
            thing_id=thing_id,
            at=datetime.fromtimestamp(use.at, UTC) if use.at else None,
        )

    noeta_host.register_model_usage(_record_model_use)
    things.register_completion(models.complete)
    workers.register_completion(models.complete)
    prakta_sdk.set_host(routing)
    plugins.set_machine_provider(machines.main_handle)
    plugins.set_bot_list(memories.bots)
    plugins.set_model_list(models.connected)

    async def _main_machine_names() -> set[str]:
        return {
            str(name)
            for machine in await machines.list_machines()
            if machine.get("is_main")
            for name in (machine.get("id"), machine.get("name"))
            if name
        }

    agents.register_main_machine(_main_machine_names)

    async def _branch_terminal(terminal_id: str) -> TerminalPlace:
        # `branch:<project>/<branch...>` opens a shell in the worktree directly
        # (workspace view with no worker); otherwise the id is a worker session.
        if terminal_id.startswith("branch:"):
            ref = terminal_id[len("branch:") :]
            project_id, sep, branch = ref.partition("/")
            if not sep or not project_id or not branch:
                raise LookupError(f"bad branch terminal ref {terminal_id}")
            workspace = await projects.resolve_workspace(f"{project_id}/{branch}")
            project = await projects.get_project(str(project_id))
            return TerminalPlace(machine_id=str(project["machine_id"]), cwd=str(workspace["cwd"]))
        # Only a worker session has a branch; a conversation has no terminal.
        session = await sessions.get(terminal_id)
        project_id, name = session.get("project_id"), session.get("branch")
        if session["kind"] != "worker" or not project_id or not name:
            raise LookupError(f"session {terminal_id} does not work on a branch")
        project = await projects.get_project(str(project_id))
        if session.get("workspace_gone"):
            raise LookupError(f"workspace of session {terminal_id} is gone")
        # An authoritative stored cwd covers both @base and legacy named rows
        # without resolving a historical label by name. New pinned rows use
        # the branch identity below.
        if not session.get("branch_id") and session.get("cwd"):
            return TerminalPlace(machine_id=str(project["machine_id"]), cwd=str(session["cwd"]))
        workspace = await projects.resolve_workspace(
            str(session.get("branch_id") or f"{project_id}/@base")
        )
        return TerminalPlace(machine_id=str(project["machine_id"]), cwd=str(workspace["cwd"]))

    live.register_terminal_handler(machines.terminal_relay(_branch_terminal))

    async def _refresh_skill_dirs() -> None:
        # Enabling/disabling or updating a plugin changes which skills the
        # host's skills plugin exposes; the swap takes effect next turn.
        noeta_host.set_plugin_skill_dirs(plugins.plugin_skill_dirs())

    async def _refresh_mcp_servers() -> None:
        # A changed MCP set rebuilds agents so the MCP plugin reconnects.
        noeta_host.set_plugin_mcp_servers(await plugins.mcp_servers())

    async def _publish_plugins() -> None:
        try:
            items = await plugins.list_installed()
            await live.publish_now("plugins", "upsert", {"items": items})
        except Exception:
            log.exception("app: publishing the plugin list failed")

    async def _refresh_workers() -> None:
        # A plugin's new settings reach its worker only through the instance
        # the reload made; running sessions keep the engine they started with.
        await workers.discover()

    async def _apply_default_model() -> None:
        # The owner picks or changes the default model in settings; agents
        # whose SOUL.md names none take it from their next turn.
        with contextlib.suppress(LookupError):
            noeta_host.set_defaults(await models.default_model(), models.default_effort)

    models_read_with: dict[str, Any] = {}

    async def _model_sources() -> list[Source]:
        inputs = await plugins.model_inputs()
        # Before asking: what changes while a slow source answers is asked for again.
        models_read_with.clear()
        models_read_with.update(inputs)
        return [
            Source(
                id=s.plugin if s.name == s.plugin else f"{s.plugin}.{s.name}",
                title=s.title,
                plugin=s.plugin,
                icon=s.icon,
                given=s.given,
                found=s.source,
                error=s.error,
            )
            for s in await plugins.model_sources()
        ]

    async def _refresh_models() -> None:
        # Asking takes as long as the slowest source: only when it can matter.
        if await plugins.model_inputs() != models_read_with:
            await models.refresh()

    models.register_sources(_model_sources)
    models.on_change(_apply_default_model)
    # An engine may offer Prakta's own models.
    models.on_change(_refresh_workers)
    plugins.on_change(_refresh_skill_dirs)
    plugins.on_change(_refresh_mcp_servers)
    plugins.on_change(noeta_host.reach_changed)
    plugins.on_change(_refresh_workers)
    # After everything a grant takes away at once; the shell reads the list
    # again when it hears of the plugins.
    plugins.on_change(_refresh_models)
    plugins.on_change(_publish_plugins)

    channel_senders = ChannelSenders(plugins, routing)
    plugins.on_change(channel_senders.sync)

    api = Api(
        database=db,
        auth=auth,
        sessions=sessions,
        tasks=tasks,
        outputs=outputs,
        memories=memories,
        chats=chats,
        workers=workers,
        projects=projects,
        machines=machines,
        agents=agents,
        routing=routing,
        asks=asks,
        things=things,
        schedules=schedules,
        setup=setup,
        usage=usage,
        models=models,
        plugins=plugins,
        live=live,
        noeta_host=noeta_host,
        ops=ops,
        config=config,
    )

    return Container(
        db=db,
        auth=auth,
        models=models,
        live=live,
        agents=agents,
        machines=machines,
        projects=projects,
        sessions=sessions,
        things=things,
        tasks=tasks,
        outputs=outputs,
        memories=memories,
        chats=chats,
        asks=asks,
        routing=routing,
        schedules=schedules,
        setup=setup,
        usage=usage,
        plugins=plugins,
        noeta_host=noeta_host,
        workers=workers,
        ops=ops,
        api=api,
        channel_senders=channel_senders,
    )


@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    """Run migrations at startup and release the pool at shutdown.

    The container is constructed once in :func:`create_app` and attached to
    ``app.state``; the lifespan only owns its connection lifecycle.
    """
    container: Container = app.state.container
    try:
        await container.start()
    except BaseException:
        # A half-started container still holds the pool and its tasks.
        await container.stop()
        raise
    try:
        yield
    finally:
        await container.stop()


def create_app(dsn: str | None = None, config: Config | None = None) -> Starlette:
    """The ASGI app used by tests and ``prakta serve``.

    Builds the single container and attaches it to ``app.state.container``;
    route handlers reach the facades there. Pass ``dsn`` to override the
    environment-selected database.
    """
    container = build_container(dsn, config)
    app = container.api.create_app(lifespan=lifespan)
    app.state.container = container
    return app
