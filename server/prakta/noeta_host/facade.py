"""The ``noeta_host`` block: embeds noeta 1.2.6 via LocalApp (Decision 1).

Owns the PostgresStore in schema ``noeta``, the LocalApp/client, agent
construction from the agents block's specs with Prakta's per-conversation policy,
and the typed task API (tasks, messages, answers, pending requests, events,
usage) the session, ask, usage and thing blocks build on.

Cycle handling: workers' agent tools are a noeta Extension that
``noeta_host`` must load, while workers deliver hand-backs through
routing/things. The extension instance is registered at composition time
through :meth:`register_extension` rather than imported by this block; the
agents block's end-of-turn sync arrives the same way through
:meth:`register_turn_end`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import msgspec
from noeta import Extension, LocalApp, Recorded
from noeta.backends.stores.postgres import PostgresStore
from noeta.core.channel import Channel
from noeta.core.channel import deliver as noeta_deliver
from noeta.core.errors import Fatal, UnknownTask
from noeta.core.provider import Provider
from noeta.core.store import TaskRow
from noeta.host.app import change_config
from noeta.host.pending import card_title, choices, pending_tree

from prakta import Facade, config
from prakta.db import Database
from prakta.models import Models

from .building import (
    AGENT_KEY,
    OUTSIDER_KEY,
    ExecPolicy,
    HostHooks,
    OutsiderFence,
    ToolGate,
    agent_of,
    build,
    conversation_of,
    is_outsider,
    secrets_deny_rules,
)
from .values import (
    EVERYTHING,
    AgentSpec,
    MemoryUse,
    ModelDelta,
    ModelUsage,
    ModelUse,
    PendingRequest,
    Reach,
    TaskEvent,
    TaskInfo,
    TaskSummary,
    TaskUsage,
    TurnEnd,
)

ProviderLike = Provider | Callable[[str], Provider]

log = logging.getLogger("prakta.noeta_host")

#: Texts added to those the runtime gives a model, as it lays them out.
PROMPTS = Path(__file__).parent / "prompts"
#: Model used to check that agents build before the host knows the default.
_CHECK_MODEL = "default"
#: Bound on channel shutdown: channels must return once ``stop`` is set, but a
#: plugin stuck in a long call is cancelled after this grace so SIGTERM cannot
#: hang the process exit (the e2e serve test allows 10 s).
_CHANNEL_STOP_GRACE = 3.0
#: Failed channel runs back off exponentially up to this bound. A run that
#: stayed up for a minute resets the failure count.
_CHANNEL_RESTART_MAX = 60.0
_CHANNEL_HEALTHY_UPTIME = 60.0


class NoetaHost(Facade):
    """Process-wide noeta embedding.

    Invariants:

    * Exactly one :class:`noeta.LocalApp` runs in the process; its store is
      ``PostgresStore(dsn, schema="noeta")`` and Prakta's schema is separate.
    * Agent objects are rebuilt from the agents block's specs and swapped
      with ``replace_agents`` only after they build (Decision 9).
    * Agent tools run in noeta's local ExecEnv on the main machine, in
      ``<work_dir>/<agent id>`` unless the task's config names another
      directory.
    * Restrictions follow the conversation: a task of an outsider
      conversation (:meth:`mark_outsider`), and every sub-agent under it,
      runs its shell in noeta's sandbox, writes only its working directory
      and its agent's ``memory/`` and never touches the secrets file or the
      private directories; every other task runs with no sandbox and no deny
      rules.
    """

    dependencies = (Database, Models)

    def __init__(
        self,
        db: Database,
        models: Models,
        *,
        schema: str = "noeta",
        secrets_path: Path | None = None,
        work_dir: Path | None = None,
        runtime_options: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.models = models
        self.schema = schema
        self.secrets_path = secrets_path or config.secrets_path()
        #: Directories no agent tool may read: backups carry the secrets file.
        self._private_dirs: list[Path] = [config.home_dir() / "backups"]
        self.work_dir = work_dir or config.work_dir()
        self._runtime_options = dict(runtime_options or {})
        #: Each with the plugin it comes from, empty for Prakta's own.
        self._extension_factories: list[tuple[str, Callable[[], Any]]] = []
        self._env_wrappers: list[Callable[[Any, Any], Any]] = []
        self._extensions: list[tuple[str, Extension]] = []
        self._reach: Reach = EVERYTHING
        self._turn_end: list[Callable[[TurnEnd], Awaitable[None]]] = []
        self._usage: list[Callable[[ModelUse], Awaitable[None]]] = []
        self._memory_uses: list[Callable[[MemoryUse], Awaitable[None]]] = []
        self._delta_sinks: list[Callable[[str, ModelDelta], None]] = []
        self._plugin_skills: dict[str, str] = {}
        self._plugin_mcp: dict[str, dict[str, Any]] = {}
        self._channels: list[Channel] = []
        #: Channel -> its own stop event and runner task, so one channel can
        #: be stopped without touching the others.
        self._channel_runners: dict[Channel, tuple[asyncio.Event, asyncio.Task[None]]] = {}
        self._channel_health: dict[Channel, dict[str, Any]] = {}
        self._stop = asyncio.Event()
        self._specs: dict[str, AgentSpec] = {}
        #: Outsider conversation ids, read synchronously by each task's exec env.
        self._outsiders: set[str] = set()
        self._default_model: str | None = None
        self._default_effort: str | None = None
        #: Agent -> the model and strength it was built with.
        self._runs_on: dict[str, dict[str, str]] = {}
        self._gate = ToolGate((), EVERYTHING)
        self._made: dict[Any, Extension] = {}
        self._hooks = HostHooks(
            self._report_turn_end,
            self._report_usage,
            self.is_outsider,
            self.runs_on,
            self._report_memory_use,
            self.memory_dir,
        )
        self._fence = OutsiderFence(
            self.is_outsider, lambda: secrets_deny_rules(self.secrets_path, self._private_dirs)
        )
        self._policy = ExecPolicy(
            work_dir=self.work_dir,
            secrets=self.secrets_path,
            outsider=self.is_outsider,
            memory_dir=self.memory_dir,
            private_dirs=lambda: tuple(self._private_dirs),
        )
        self.app: LocalApp | None = None
        self.client: Any = None

    # ------------------------------------------------------------ lifecycle

    async def start(
        self,
        *,
        agents: Sequence[AgentSpec],
        provider: ProviderLike,
        default_model: str | None = None,
        default_effort: str | None = None,
    ) -> None:
        """Create the store and LocalApp and start its worker and channels.

        ``provider`` is a noeta Provider or a ``model -> Provider`` function
        (from the models block); ``default_model`` and ``default_effort``
        are for agents whose ``SOUL.md`` names none (the model is the models
        block's default when omitted). Registered extension factories are built here.
        """
        if self.app is not None:
            raise RuntimeError("the noeta host is already started")
        if default_model is None:
            with contextlib.suppress(LookupError):  # no model yet: set later
                default_model = await self.models.default_model()
        self._default_model = default_model
        self._default_effort = default_effort
        self._extensions = [(plugin, factory()) for plugin, factory in self._extension_factories]
        self._gate = ToolGate(self._extensions, self._reach)
        self._specs = {spec.id: spec for spec in agents}
        built = self._build(self._specs.values(), default_model or _CHECK_MODEL)
        store = PostgresStore(self.db.dsn, schema=self.schema)
        options = {
            "env_for": self._env_for,
            "prompt_dirs": [str(PROMPTS)],
            **self._runtime_options,
        }
        self.app = LocalApp(store, built, _catalog_misses_fail_the_call(provider), **options)
        self.client = self.app.client
        self.app.deltas(self._relay_delta)
        self._stop = asyncio.Event()
        await self.app.start()
        for channel in self._channels:
            self._run_channel(channel)

    async def stop(self) -> None:
        """Stop the channels and LocalApp and close the noeta store."""
        if self.app is None:
            return
        self._stop.set()
        for stop, _task in self._channel_runners.values():
            stop.set()
        # The stop event tells well-behaved channels to finish; a channel
        # stuck inside a long call (e.g. a serial batch of subprocesses) is
        # cancelled after the grace so process shutdown stays bounded.
        tasks = [task for _stop, task in self._channel_runners.values()]
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=_CHANNEL_STOP_GRACE)
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        self._channel_runners.clear()
        self._channel_health.clear()
        app, self.app, self.client = self.app, None, None
        await app.stop()
        await self._hooks.drain()

    # --------------------------------------------------------------- agents

    def check_agents(self, agents: Sequence[AgentSpec]) -> None:
        """Raise ``ValueError`` when ``agents`` cannot be built as noeta
        agents; nothing is swapped."""
        self._build(agents, self._default_model or _CHECK_MODEL)

    async def replace_agents(self, agents: Sequence[AgentSpec]) -> None:
        """Swap the live agent set: tasks pick the new agents up from their
        next turn. Raises ``ValueError`` (and keeps the live set) when they
        do not build."""
        specs = {spec.id: spec for spec in agents}
        if self.app is None:
            self.check_agents(list(specs.values()))
            self._specs = specs
            return
        built = self._build(specs.values(), self._default_model or _CHECK_MODEL)
        self._specs = specs
        self.app.replace_agents(built)

    async def agent_ids(self) -> list[str]:
        """The live agents' ids, sorted."""
        return sorted(self._specs)

    def mark_outsider(self, *conversation_ids: str) -> None:
        """Mark conversations (by their first task id) as holding people
        other than the owner: their tasks, continuation segments and
        sub-agents run restricted. A mark is never lifted."""
        self._outsiders.update(conversation_of(c) for c in conversation_ids if c)

    def is_outsider(self, task: Any) -> bool:
        """Whether a task runs in an outsider conversation: ``task`` is its
        noeta ``TaskState`` or ``TaskView``, a tool's ``ToolContext``, or a
        (root) task id. A sub-agent answers as its root."""
        return is_outsider(task, self._outsiders)

    def set_plugin_skill_dirs(self, dirs: Mapping[str, str]) -> None:
        """Replace the plugins' skill directories (directory -> plugin name)
        every agent reads besides its own; their skills are named
        ``<plugin>:<skill>``. Takes effect from each task's next turn."""
        if dict(dirs) == self._plugin_skills:
            return
        self._plugin_skills = dict(dirs)
        self._rebuild()

    def set_plugin_mcp_servers(self, servers: Mapping[str, dict[str, Any]]) -> None:
        """Replace plugin-declared MCP servers. Each config may carry the
        manifest's internal ``audience`` marker; owner-only servers are
        filtered for each task before noeta resolves their credentials. A
        change rebuilds agents so the MCP plugin reconnects."""
        if dict(servers) == self._plugin_mcp:
            return
        self._plugin_mcp = dict(servers)
        self._rebuild()

    def register_reach(self, reach: Reach) -> None:
        """What each Bot may use; before :meth:`start`. Call
        :meth:`reach_changed` when an answer of it changes."""
        self._reach = reach

    async def reach_changed(self) -> None:
        """Build the Bots again: a plugin, action or skill was switched for
        one of them. Takes effect from each task's next turn."""
        self._rebuild()

    def set_defaults(self, model: str, effort: str) -> None:
        """The model and strength of agents whose ``SOUL.md`` names none,
        from their next turn on."""
        if (model, effort) == (self._default_model, self._default_effort):
            return
        self._default_model, self._default_effort = model, effort
        self._rebuild()

    def runs_on(self, state: Any) -> dict[str, str]:
        """The ``model`` and ``effort`` a task's next call uses: picked for
        the task, else its Bot's, else the defaults."""
        own = {k: str(state.config[k]) for k in ("model", "effort") if state.config.get(k)}
        return {**self._runs_on.get(state.agent, {}), **own}

    async def pick_model(self, task_id: str, *, model: str, effort: str) -> None:
        """Run a task on ``model`` and ``effort`` from its next call; empty
        follows its Bot again."""
        await change_config(
            self._client(), task_id, {"model": model or None, "effort": effort or None}
        )

    @property
    def default_model(self) -> str | None:
        return self._default_model

    def agent_of(self, state: Any) -> str:
        """The Prakta agent a task (its noeta ``TaskState`` or ``TaskView``)
        runs for; a sub-agent's is its root's."""
        return agent_of(getattr(state, "state", state))

    def _rebuild(self) -> None:
        if self.app is not None:
            self.app.replace_agents(
                self._build(self._specs.values(), self._default_model or _CHECK_MODEL)
            )

    def protect(self, directory: Path) -> None:
        """Keep an outsider conversation's tools out of ``directory`` too,
        from their next call on."""
        if directory not in self._private_dirs:
            self._private_dirs.append(directory)

    def cwd_for(self, agent_id: str) -> Path:
        """The working directory an agent's tools run in."""
        return self._policy.cwd_for(agent_id)

    def memory_dir(self, agent_id: str) -> Path | None:
        """Where an agent's memories are; None for one there is not."""
        spec = self._specs.get(agent_id)
        return spec.memory_dir if spec is not None else None

    def _build(self, specs: Iterable[AgentSpec], model: str) -> list[Any]:
        built = build(
            specs,
            model=model,
            effort=self._default_effort,
            extensions=[
                *self._extensions,
                *(("", ext) for ext in (self._hooks, self._fence, self._gate)),
            ],
            made=self._made,
            plugin_skills=self._plugin_skills,
            plugin_mcp=self._plugin_mcp,
            outsider=self.is_outsider,
            reach=self._reach,
        )
        self._runs_on = {
            a.name: {"model": a.model, **({"effort": a.effort} if a.effort else {})} for a in built
        }
        return built

    # ---------------------------------------------------------------- seams

    def register_extension(self, factory: Callable[[], Any], *, plugin: str = "") -> None:
        """Register a factory for a noeta Extension loaded into every agent,
        or into those that use ``plugin``. Factories run at :meth:`start`, so
        blocks that depend on noeta_host can contribute tools without a
        construction cycle."""
        self._extension_factories.append((plugin, factory))

    def wrap_exec_env(self, wrapper: Callable[[Any, Any], Any]) -> None:
        """Lay ``wrapper(task_state, env)`` over the exec env each task's tools
        get, outermost last (a host that replays recorded commands instead of
        running them). Wrappers apply to tools run after registration."""
        self._env_wrappers.append(wrapper)

    def _env_for(self, state: Any) -> Any:
        env: Any = self._policy.env_for(state)
        for wrapper in self._env_wrappers:
            env = wrapper(state, env)
        return env

    def register_channel(self, channel: Channel) -> None:
        """Run a noeta Channel while the host runs (started now when the
        host already is)."""
        if channel in self._channels:
            return
        self._channels.append(channel)
        if self.app is not None:
            self._run_channel(channel)

    async def unregister_channel(self, channel: Channel) -> None:
        """Stop one channel's task and drop it; every other channel keeps
        running. A channel queued before the host started is dropped only."""
        self._channels = [existing for existing in self._channels if existing is not channel]
        runner = self._channel_runners.pop(channel, None)
        self._channel_health.pop(channel, None)
        if runner is None:
            return
        stop, task = runner
        stop.set()
        _, pending = await asyncio.wait({task}, timeout=_CHANNEL_STOP_GRACE)
        for stuck in pending:
            stuck.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def register_turn_end(self, callback: Callable[[TurnEnd], Awaitable[None]]) -> None:
        """Call ``callback`` after each turn of every agent task ends (the
        agents block commits what the agent changed on disk). Runs in the
        background; a failure is logged."""
        self._turn_end.append(callback)

    def register_model_usage(self, callback: Callable[[ModelUse], Awaitable[None]]) -> None:
        """Call ``callback`` with each model call's usage as an agent task
        records it (kept and dropped replies, side calls). Runs in the
        background; a failure is logged."""
        self._usage.append(callback)

    def register_memory_use(self, callback: Callable[[MemoryUse], Awaitable[None]]) -> None:
        """Call ``callback`` when a task read, was handed or changed files of
        its Bot's memory. Runs in the background; a failure is logged."""
        self._memory_uses.append(callback)

    async def _report_memory_use(self, use: MemoryUse) -> None:
        for callback in list(self._memory_uses):
            await callback(use)

    async def _report_usage(self, use: ModelUse) -> None:
        for callback in list(self._usage):
            try:
                await callback(use)
            except Exception:
                log.exception("noeta_host: a model usage callback failed")

    def channel_health(self, name: str | None = None) -> list[dict[str, Any]]:
        """Run/restart state by channel name.

        ``running`` only says the channel's ``run`` has not returned: a noeta
        channel reports no provider connectivity, so one retrying a dropped
        connection inside ``run`` still counts as running. Error text contains
        only the exception type: provider exceptions can include request URLs
        or credentials and must not reach API status.
        """
        out = []
        for channel, state in self._channel_health.items():
            channel_name = str(getattr(channel, "name", "") or "")
            if name is not None and channel_name != name:
                continue
            out.append({"name": channel_name, **state})
        return out

    def _run_channel(self, channel: Channel) -> None:
        stop = asyncio.Event()
        state: dict[str, Any] = {
            "running": False,
            "last_error": "",
            "restarts": 0,
        }
        self._channel_health[channel] = state
        task = asyncio.create_task(self._supervise_channel(channel, stop, state))
        self._channel_runners[channel] = (stop, task)

    async def _supervise_channel(
        self, channel: Channel, stop: asyncio.Event, state: dict[str, Any]
    ) -> None:
        failures = 0
        while not stop.is_set():
            began = time.monotonic()
            state["running"] = True
            try:
                await channel.run(self._client(), stop)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - supervision must survive plugin failures
                # Deliberately no ``str(exc)``: it may contain provider secrets.
                error = type(exc).__name__
            else:
                error = "" if stop.is_set() else "channel returned before stop"
            state["running"] = False
            if stop.is_set():
                break
            if time.monotonic() - began >= _CHANNEL_HEALTHY_UPTIME:
                failures = 0
            failures += 1
            state["restarts"] = failures
            state["last_error"] = error or "channel stopped"
            wait = min(_CHANNEL_RESTART_MAX, 2.0 ** min(failures - 1, 6))
            log.warning(
                "noeta_host: channel %s stopped (%s); restarting in %.0fs",
                getattr(channel, "name", channel),
                state["last_error"],
                wait,
            )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), wait)
        state["running"] = False

    async def _report_turn_end(self, turn: TurnEnd) -> None:
        # One failing hook (a git lock in the agents' commit) must not cost
        # the others their turn: thing attribution and ask sync come later.
        for callback in list(self._turn_end):
            try:
                await callback(turn)
            except Exception:
                log.exception("noeta_host: a turn-end callback failed for %s", turn.task_id)

    def _client(self) -> Any:
        if self.client is None:
            raise RuntimeError("the noeta host is not started")
        return self.client

    # ---------------------------------------------------------------- tasks

    def _task_config(
        self, agent: str, config: dict[str, Any] | None, task_id: str | None
    ) -> dict[str, Any]:
        merged = dict(config or {})
        merged[AGENT_KEY] = agent
        if merged.get(OUTSIDER_KEY) or (task_id and self.is_outsider(task_id)):
            merged[OUTSIDER_KEY] = True
            merged["cwd"] = str(self.cwd_for(agent))
        else:
            merged.setdefault("cwd", str(self.cwd_for(agent)))
        return merged

    def _known(self, agent: str) -> None:
        if agent not in self._specs:
            raise KeyError(f"unknown agent {agent!r}")

    async def create_task(
        self,
        agent: str,
        input: str | None = None,
        *,
        task_id: str | None = None,
        config: dict[str, Any] | None = None,
        dedupe_key: str | None = None,
        history_from: str | None = None,
    ) -> str:
        """Create a conversation task for the agent with id ``agent``,
        optionally with its first message; returns the task id. Raises
        ``KeyError`` for an unknown agent. ``history_from`` continues an
        ended segment's conversation in the new task."""
        self._known(agent)
        self.cwd_for(agent).mkdir(parents=True, exist_ok=True)
        return await self._client().create(
            agent,
            input,
            task_id=task_id,
            config=self._task_config(agent, config, task_id),
            dedupe_key=dedupe_key,
            history_from=history_from,
        )

    async def deliver(
        self,
        task_id: str,
        agent: str,
        text: str,
        *,
        dedupe_key: str,
        source: str = "channel",
        sender: str = "",
        config: dict[str, Any] | None = None,
    ) -> str:
        """Post an outside message to the conversation ``task_id`` (created
        for ``agent`` the first time, continued as ``<id>.2``... once ended);
        idempotent per ``dedupe_key``. Returns the task it went to."""
        self._known(agent)
        self.cwd_for(agent).mkdir(parents=True, exist_ok=True)
        return await noeta_deliver(
            self._client(),
            task_id=task_id,
            agent=agent,
            message=text,
            dedupe_key=dedupe_key,
            config=self._task_config(agent, config, task_id),
            source=source,
            sender=sender,
        )

    async def send(
        self, task_id: str, text: str, *, when: str = "next_turn", dedupe_key: str | None = None
    ) -> int:
        """Send a message (``when="now"`` joins the running turn at its next
        step, Decision 23); returns its inbox seq."""
        if when not in ("now", "next_turn"):
            raise ValueError(f"when must be 'now' or 'next_turn', not {when!r}")
        try:
            return await self._client().send(task_id, text, when=when, dedupe_key=dedupe_key)
        except UnknownTask as exc:
            raise KeyError(task_id) from exc

    async def answer(
        self,
        task_id: str,
        request_id: str,
        decision: str | None = None,
        *,
        always: bool = False,
        data: Any = None,
    ) -> int:
        """Answer an approval (``"allow"``/``"deny"``) or a question
        (``data``); idempotent per request id."""
        return await self._client().answer(task_id, request_id, decision, always=always, data=data)

    async def cancel(self, task_id: str, reason: str = "", *, turn_only: bool = False) -> None:
        """End the task, or stop only its current turn."""
        await self._client().cancel(task_id, reason, turn_only=turn_only)

    async def sub_agents(self) -> dict[str, list[TaskInfo]]:
        """The sub-agents still at work, by the root task they work for."""
        out: dict[str, list[TaskInfo]] = {}
        for status in ("ready", "running", "waiting"):
            for row in await self._client().tasks(status=status, limit=10_000):
                if row.parent_id is not None and row.waiting_on != "input":
                    out.setdefault(row.root_id, []).append(_info(row))
        return out

    async def stop_sub_agents(self, task_id: str, reason: str = "") -> bool:
        """End the root task's sub-agents and wait until they have; says
        whether there were any. Their ends wake the task."""
        there = (await self.sub_agents()).get(task_id, ())
        for child in there:
            if child.parent_id == task_id:
                await self._client().cancel(child.task_id, reason)
        while (await self.sub_agents()).get(task_id):
            await asyncio.sleep(0.05)
        return bool(there)

    async def archive(self, task_id: str, archived: bool = True) -> None:
        """Mark a root task archived (or not) for resume lists."""
        assert self.app is not None
        await self.app.archive(task_id, archived)

    async def task_row(self, task_id: str) -> TaskInfo:
        """The task's row; raises ``KeyError`` for an unknown task."""
        try:
            row = await self._client().get(task_id)
        except UnknownTask as exc:
            raise KeyError(task_id) from exc
        return _info(row)

    async def wait(self, task_id: str, *, after: int = 0, timeout: float | None = None) -> TaskInfo:
        """Wait until the task, past event ``after``, waits (for input, a
        person's answer, its children) or ends; returns its row."""
        client = self._client()

        async def settle() -> TaskRow:
            async for event in self.watch(task_id, after):
                if event.type in ("Waiting", "TaskEnded"):
                    break
            # The row is released after the Waiting event's own records land.
            return await client.wait(task_id)

        return _info(await asyncio.wait_for(settle(), timeout))

    async def events(
        self, task_id: str, after: int = 0, *, limit: int | None = None
    ) -> list[TaskEvent]:
        """Recorded events after seq ``after``."""
        records = await self._client().events(task_id, after, limit=limit)
        return [_event(task_id, rec) for rec in records]

    async def watch(self, task_id: str, after: int = 0) -> AsyncIterator[TaskEvent]:
        """The task's events from ``after`` on, live, until the task ends.
        Raises ``KeyError`` for an unknown task."""
        try:
            async for rec in self._client().watch(task_id, after):
                yield _event(task_id, rec)
        except UnknownTask as exc:
            raise KeyError(task_id) from exc

    def deltas(self, sink: Callable[[str, ModelDelta], None]) -> Callable[[], None]:
        """Live model output: ``sink(task_id, delta)`` per streamed text or
        thinking fragment of every task, whether added before or after the
        host starts. Returns the unsubscribe function."""
        self._delta_sinks.append(sink)

        def unsubscribe() -> None:
            if sink in self._delta_sinks:
                self._delta_sinks.remove(sink)

        return unsubscribe

    def _relay_delta(self, task_id: str, delta: Any) -> None:
        if delta.kind not in ("text", "thinking") or not delta.text:
            return
        value = ModelDelta(delta.kind, delta.text, delta.call_seq, delta.attempt)
        for sink in list(self._delta_sinks):
            # Called from inside the model call: a failing sink must not end the turn.
            try:
                sink(task_id, value)
            except Exception:
                log.exception("noeta_host: a delta sink failed")

    async def pending_tree(self, task_id: str) -> list[PendingRequest]:
        """What the task and its live descendants wait on a person for."""
        items = await pending_tree(self._client(), task_id)
        return [
            PendingRequest(
                task_id=item.task_id,
                request_id=item.request_id,
                kind=item.kind,
                agent=item.agent,
                tool=item.tool,
                input=dict(item.input),
                title=card_title(item, task_id),
                prompt=item.prompt,
                choices=tuple(choices(item.detail)) if item.kind == "approval" else (),
                detail=dict(item.detail),
            )
            for item in items
        ]

    async def summaries(
        self, limit: int = 50, *, archived: bool | None = None
    ) -> list[TaskSummary]:
        """The most recently updated root tasks."""
        assert self.app is not None
        rows = await self.app.summaries(limit, archived=archived)
        return [
            TaskSummary(
                task_id=str(row["task_id"]),
                agent=str(row["agent"]),
                status=str(row["status"]),
                waiting_on=row.get("waiting_on"),
                end_status=row.get("end_status"),
                title=str(row.get("title") or ""),
                prompt=str(row.get("prompt") or ""),
                archived=bool(row.get("archived")),
                updated_at=float(row.get("updated_at") or 0.0),
            )
            for row in rows
        ]

    async def usage(self, task_id: str, *, tree: bool = False) -> TaskUsage:
        """Tokens the task's model calls used, by model: replies, dropped
        replies and side calls (``spent``). ``tree`` adds its sub-agents."""
        totals: dict[str, ModelUsage] = {}
        pending = [task_id]
        client = self._client()
        while pending:
            current = pending.pop()
            _add_usage(totals, await self.events(current))
            if tree:
                pending.extend(
                    row.task_id for row in await client.tasks(parent_id=current, limit=10_000)
                )
        return TaskUsage(task_id=task_id, by_model=totals)


def _catalog_misses_fail_the_call(provider: ProviderLike) -> ProviderLike:
    """A model the catalog does not serve (none set up yet, or a SOUL.md
    naming one it lacks) fails the model call as a model error, which noeta
    records as the turn's failure, instead of an internal error."""
    if not callable(provider) or hasattr(provider, "complete"):
        return provider
    provider_for = provider

    def serve(model: str) -> Provider:
        try:
            return provider_for(model)
        except KeyError as exc:
            raise Fatal(str(exc.args[0] if exc.args else exc)) from None

    return serve


def _info(row: TaskRow) -> TaskInfo:
    return TaskInfo(
        task_id=row.task_id,
        root_id=row.root_id,
        agent=row.agent,
        status=row.status,
        waiting_on=row.waiting_on,
        end_status=row.end_status,
        parent_id=row.parent_id,
        last_seq=row.last_seq,
        created_at=row.created_at,
        updated_at=row.updated_at,
        inbox_read_seq=row.inbox_read_seq,
    )


def _event(task_id: str, rec: Recorded) -> TaskEvent:
    data = msgspec.to_builtins(rec.event)
    return TaskEvent(task_id=task_id, seq=rec.seq, at=rec.at, type=str(data["type"]), data=data)


_USAGE_RECORDS = frozenset({"spent", "continue", "turn_done"})


def _add_usage(totals: dict[str, ModelUsage], events: list[TaskEvent]) -> None:
    model = ""
    for event in events:
        data = event.data
        usage: Any = None
        name = ""
        if event.type == "TaskCreated":
            model = str((data.get("config") or {}).get("model") or "")
        elif event.type == "ModelCalled":
            model = str(data.get("model") or model)
        elif event.type == "ModelReplied":
            response = data.get("response") or {}
            usage, name = response.get("usage"), str(response.get("model") or "")
        elif (
            event.type == "ExtensionRecorded"
            and data.get("extension") == "core"
            and data.get("kind") in _USAGE_RECORDS
        ):
            record = data.get("data") or {}
            usage, name = record.get("usage"), str(record.get("model") or "")
        if isinstance(usage, dict):
            key = name or model
            old = totals.get(key, ModelUsage())
            totals[key] = ModelUsage(
                uncached=old.uncached + int(usage.get("uncached", 0)),
                cache_read=old.cache_read + int(usage.get("cache_read", 0)),
                cache_write=old.cache_write + int(usage.get("cache_write", 0)),
                output=old.output + int(usage.get("output", 0)),
                reasoning=old.reasoning + int(usage.get("reasoning", 0)),
                calls=old.calls + 1,
            )
