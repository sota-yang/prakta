"""Agent specs as noeta agents, with Prakta's per-conversation policy.

Every agent runs Prakta's plugin list, whatever its ``SOUL.md`` names: the
policy below must hold even after an agent rewrites its own file. Its other
agent-file fields (``skills``, ``mcpServers``, ``hooks``, ...) still reach
their plugins. Inline and plugin MCP servers additionally pass through the
conversation's audience filter before noeta receives their credentials.

Restrictions follow the conversation, not the agent: a task of a
conversation with people other than the owner (an outsider conversation)
runs its shell in noeta's sandbox and its file tools fenced and kept off the
secrets; every other task has the owner's own reach, with no sandbox and no
deny rules. One agent definition serves both: :class:`ExecPolicy` and
:class:`OutsiderFence` decide per task.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import logging
import os
import posixpath
import re
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

import msgspec
from noeta import Agent, Deny, Extension, TaskState, TaskView, ToolUse
from noeta.agents import builtin_agent_files
from noeta.agents.agent_files import AgentFile, PluginEntry, build_agents
from noeta.backends.execenvs.local import LocalExecEnv
from noeta.core import registry
from noeta.core.events import (
    ExtensionRecorded,
    ModelCalled,
    ModelReplied,
    Recorded,
    TaskEnded,
    Waiting,
)
from noeta.core.extension import ToolChanges
from noeta.core.tool import ToolOutput
from noeta.core.types import Usage
from noeta.plugins.skills import Skills
from noeta.plugins.skills.registry import SkillRegistry
from noeta.toolkit.sandbox import SandboxSettings

from prakta.config import CONVERSATION_ENV

from .values import EVERYTHING, AgentSpec, MemoryUse, ModelUse, Reach, TurnEnd

log = logging.getLogger("prakta.noeta_host")

#: Task config key naming the Prakta agent a task runs for; children inherit
#: it, so a sub-agent runs under its root agent's policy.
AGENT_KEY = "prakta_agent"
#: Task config key set on the tasks of an outsider conversation; children
#: inherit it, so a sub-agent stays as restricted as its root.
OUTSIDER_KEY = "prakta_outsider"

#: Plugins no Prakta agent runs: Prakta's schedules block owns scheduling.
DISABLED_PLUGINS = ("schedule",)

#: noeta's built-in sub-agent types every agent may start with ``Agent``.
SUBAGENT_TYPES = ("general-purpose", "Explore", "Plan")

#: Hosts a sandboxed shell's commands may reach: every public host (local
#: and metadata addresses stay refused by the sandbox's filter).
SANDBOX_DOMAINS = ("*",)


def agent_of(state: TaskState) -> str:
    """The Prakta agent a task runs for."""
    value = state.config.get(AGENT_KEY)
    return value if isinstance(value, str) and value else state.agent


_CONTINUATION = re.compile(r"\.\d+$")


def conversation_of(task_id: str) -> str:
    """The conversation a root task id belongs to: continuation segments
    (``<id>.2``...) carry their first segment's id."""
    return _CONTINUATION.sub("", task_id)


def conversation_env(ctx: Any) -> Mapping[str, str]:
    """The owning root conversation for one shell command, including when
    the command runs in a sub-agent or a continuation segment."""
    root = getattr(ctx, "root_id", "") or getattr(ctx, "task_id", "")
    if not isinstance(root, str) or not root:
        return {}
    return {CONVERSATION_ENV: conversation_of(root)}


def is_outsider(task: Any, conversations: frozenset[str] | set[str]) -> bool:
    """Whether ``task`` runs in one of the outsider ``conversations``.
    ``task`` is a noeta ``TaskState`` or ``TaskView``, a ``ToolContext``, or
    a (root) task id; a sub-agent counts by its root."""
    if isinstance(task, str):
        return conversation_of(task) in conversations
    inner = getattr(task, "state", None)
    if getattr(task, "config", None) is None and hasattr(inner, "config"):
        task = inner
    config = getattr(task, "config", None)
    if isinstance(config, Mapping) and config.get(OUTSIDER_KEY):
        return True
    root = getattr(task, "root_id", "") or getattr(task, "task_id", "")
    return isinstance(root, str) and bool(root) and conversation_of(root) in conversations


def _escape(path: str) -> str:
    return re.sub(r"([()\\])", r"\\\1", path)


def _spellings(path: Path) -> set[str]:
    return {str(path.expanduser().absolute()), os.path.realpath(path.expanduser())}


def secrets_deny_rules(secrets: Path, private_dirs: Sequence[Path] = ()) -> list[str]:
    """Permission rules keeping an outsider conversation's tools off the
    secrets file and the private directories (backups hold copies of it):
    the file tools and the shell commands that name them (noeta's rule
    check)."""
    files = sorted(_spellings(secrets))
    dirs = sorted({s for d in private_dirs for s in _spellings(d)})
    targets = [_escape(p) for p in files] + [f"{_escape(d)}/**" for d in dirs]
    return [f"{tool}(/{t})" for t in targets for tool in ("Read", "Edit")]


#: Environment variables unset in a sandboxed shell: the database URL and
#: anything named like a key, token, secret or password. The server's own
#: environment would otherwise reach the commands it runs.
SECRET_ENV = re.compile(
    r"(?:^|_)(?:TOKEN|SECRETS?|PASSWORD|PASSWD|KEY|APIKEY|CREDENTIALS?)(?:_|$)"
    r"|DATABASE_URL$|^PGPASS"
)


def secret_env(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    names = os.environ if environ is None else environ
    return tuple(sorted(n for n in names if SECRET_ENV.search(n.upper())))


def resolve_plugin_mcp(
    servers: Mapping[str, Mapping[str, Any]],
    task: Any,
    outsider: Callable[[Any], bool] | None = None,
) -> dict[str, dict[str, Any]]:
    """The MCP configurations one task may receive.

    Owner-audience servers are omitted before noeta resolves connections, so
    their commands, URLs, env and headers do not reach an outsider task.
    ``task`` may be a root, continuation segment or child; the existing
    :func:`is_outsider` policy normalizes all three.
    """
    restricted = outsider(task) if outsider is not None else is_outsider(task, set())
    out: dict[str, dict[str, Any]] = {}
    for name, raw in servers.items():
        server = dict(raw)
        audience = server.pop("audience", "owner")
        if restricted and audience != "all":
            continue
        out[name] = server
    return out


class PluginMcpResolver:
    """Task-callable MCP configuration with value identity. noeta caches
    extension instances by frozen argument values; equal server configs must
    reuse the same extension across unrelated agent rebuilds."""

    def __init__(
        self,
        servers: Mapping[str, Mapping[str, Any]],
        outsider: Callable[[Any], bool] | None,
    ) -> None:
        self._servers = dict(servers)
        self._outsider = outsider

    def __call__(self, task: Any) -> dict[str, dict[str, Any]]:
        return resolve_plugin_mcp(self._servers, task, self._outsider)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, PluginMcpResolver)
            and self._servers == other._servers
            and self._outsider == other._outsider
        )

    def __hash__(self) -> int:
        return hash((self._outsider, _config_key(self._servers)))


def _config_key(value: Any) -> Any:
    if isinstance(value, Mapping):
        return tuple(sorted((str(k), _config_key(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_config_key(v) for v in value)
    return value


def inline_agent_mcp(file: AgentFile) -> dict[str, Any]:
    """The inline servers from an agent file's ``mcpServers`` field. They are
    owner-audience just like plugin servers without an explicit ``all``."""
    out: dict[str, Any] = {}
    for item in file.extra.get("mcpServers") or []:
        if isinstance(item, dict):
            out.update(item)
    return out


def _bot_mcp(
    spec: AgentSpec, plugin_mcp: Mapping[str, Mapping[str, Any]], reach: Reach
) -> dict[str, dict[str, Any]]:
    """The plugins' servers ``spec`` may use, without the ``plugin`` marker."""
    out = {}
    for name, raw in plugin_mcp.items():
        server = dict(raw)
        plugin = server.pop("plugin", "")
        if not plugin or reach.uses(spec.id, plugin):
            out[name] = server
    return out


def plugin_entries(
    spec: AgentSpec,
    *,
    plugin_skills: Mapping[str, str] | None = None,
    plugin_mcp: Mapping[str, Mapping[str, Any]] | None = None,
    agent_mcp: Mapping[str, Any] | None = None,
    outsider: Callable[[Any], bool] | None = None,
    reach: Reach = EVERYTHING,
    recall_model: str | None = None,
) -> tuple[PluginEntry, ...]:
    ordered = dict(agent_mcp or {})
    for name, server in _bot_mcp(spec, plugin_mcp or {}, reach).items():
        ordered.setdefault(name, server)
    mcp_servers = PluginMcpResolver(ordered, outsider)
    # Memory before instructions: the instructions plugin then shows MEMORY.md.
    return (
        ("permissions", {}),
        ("hooks", {}),
        ("shell", {"bash": {"shell_env": conversation_env}}),
        ("fs", {}),
        (
            "skills",
            {
                "dirs": [str(d) for d in spec.skill_dirs],
                "plugin_dirs": {
                    d: plugin
                    for d, plugin in (plugin_skills or {}).items()
                    if reach.uses(spec.id, plugin)
                },
                "workspace": False,
            },
        ),
        ("memory", {"directory": str(spec.memory_dir), "recall_model": recall_model}),
        ("instructions", {"file": str(spec.user_md)}),
        ("environment", {}),
        ("todos", {}),
        ("subtasks", {"agents": list(SUBAGENT_TYPES)}),
        ("ask_user", {}),
        ("web", {}),
        ("mcp", {"servers": mcp_servers}),
        ("empty_reply", {}),
        ("compaction", {}),
    )


def subagent_entries(file: AgentFile) -> tuple[PluginEntry, ...]:
    """A built-in sub-agent's plugins: its file's tool choices, nothing read
    from the owner's home (instructions, skills, settings files)."""
    own = dict(file.plugins or ())
    return (
        ("permissions", {}),
        ("hooks", {}),
        ("shell", {"bash": {"shell_env": conversation_env}}),
        ("fs", dict(own.get("fs") or {})),
        ("environment", dict(own.get("environment") or {})),
        ("web", {}),
        ("mcp", {}),
        # No agent types: it cannot delegate further, but it hands back.
        ("subtasks", {}),
        ("empty_reply", {}),
        ("compaction", {}),
    )


@functools.cache
def subagent_files() -> tuple[AgentFile, ...]:
    return tuple(
        dataclasses.replace(f, plugins=subagent_entries(f))
        for f in builtin_agent_files()
        if f.name in SUBAGENT_TYPES
    )


class SwitchedSkills(Skills):
    """The skills plugin without the skills switched off for one Bot."""

    def __init__(self, base: Skills, off: frozenset[str]) -> None:
        super().__init__(
            dirs=base.dirs,
            plugin_dirs=base.plugin_dirs,
            workspace=base.workspace,
            preload=base.preload,
        )
        self.off = off

    async def _load(self, *args: Any) -> SkillRegistry:
        found = await super()._load(*args)
        kept = {name: skill for name, skill in found.items() if name not in self.off}
        return SkillRegistry(kept, {name: found.tier_of(name) for name in kept})


class SwitchedOff(Extension):
    """Takes the place of a plugin's extension in a Bot that does not use the
    plugin: noeta fails a conversation that ran with an extension its agent no
    longer has. It folds the extension's records and does nothing else."""

    def __init__(self, base: Extension) -> None:
        self.name = base.name
        self.folds = base.folds  # type: ignore[misc]
        self.initial_state = base.initial_state
        self.reduce = base.reduce
        self.continue_state = base.continue_state


#: noeta's tools that work around Prakta: a worktree it does not know, and
#: messages into any other conversation of this server. Never offered; the text
#: answers a model that calls one all the same.
NOT_FOR_BOTS = {
    name: "Not in Prakta: changing code is a Worker's job, on a branch of its own."
    for name in ("EnterWorktree", "ExitWorktree")
} | {
    name: "Not in Prakta: a sub-agent ends with its result; start another one."
    for name in ("SendMessage", "ListAgents")
}


class ToolGate(Extension):
    """Loaded into every agent. Withholds what no Bot is to use, and task by
    task the tools of plugins its Bot does not use: a sub-agent type is shared
    by all Bots."""

    #: As in the conversations that already ran with it.
    name = "prakta_plugin_gate"

    def __init__(self, extensions: Sequence[tuple[str, Extension]], reach: Reach) -> None:
        self._extensions = [(plugin, ext) for plugin, ext in extensions if plugin]
        self._reach = reach

    def tool_changes(self, view: TaskView, offered: Sequence[Any]) -> ToolChanges | None:
        bot_id = agent_of(view.state)
        withheld = NOT_FOR_BOTS | {
            tool.name: f"The {plugin} plugin is switched off for this Bot."
            for plugin, ext in self._extensions
            if not self._reach.uses(bot_id, plugin)
            for tool in ext.tools(view)
        }
        return ToolChanges(withhold=withheld)


def _within_reach(
    agent: Agent,
    extensions: Sequence[tuple[str, Extension]],
    made: dict[Any, Extension],
    reach: Reach,
) -> Agent:
    """A Bot's agent without what the owner switched off for it."""
    unused = {id(e) for plugin, e in extensions if plugin and not reach.uses(agent.name, plugin)}
    off = frozenset(reach.skills_off(agent.name))
    kept: list[Extension] = []
    for ext in agent.extensions:
        if id(ext) in unused:
            ext = made.setdefault((SwitchedOff, id(ext)), SwitchedOff(ext))
        elif off and type(ext) is Skills:
            ext = made.setdefault((SwitchedSkills, id(ext), off), SwitchedSkills(ext, off))
        kept.append(ext)
    return dataclasses.replace(agent, extensions=tuple(kept))


def build(
    specs: Iterable[AgentSpec],
    *,
    model: str,
    effort: str | None = None,
    extensions: Sequence[tuple[str, Extension]],
    made: dict[Any, Extension],
    plugin_skills: Mapping[str, str] | None = None,
    plugin_mcp: Mapping[str, Mapping[str, Any]] | None = None,
    outsider: Callable[[Any], bool] | None = None,
    reach: Reach = EVERYTHING,
) -> list[Agent]:
    """noeta agents for ``specs`` plus the built-in sub-agent types, each
    within its ``reach``. ``model`` and ``effort`` are for those whose file
    names none. ``extensions`` pair each extension with the plugin
    it comes from (empty: Prakta itself). Raises ``ValueError`` when one
    cannot be built (a bad plugin argument its file implies)."""
    # Sub-agent types first: an agent with one's name replaces it.
    files = list(subagent_files())
    bots = set()
    for spec in specs:
        bots.add(spec.id)
        if spec.file.name != spec.id:
            raise ValueError(f"agent {spec.id!r}: its noeta name is {spec.file.name!r}")
        entries = plugin_entries(
            spec,
            plugin_skills=plugin_skills,
            plugin_mcp=plugin_mcp,
            agent_mcp=inline_agent_mcp(spec.file),
            outsider=outsider,
            reach=reach,
            recall_model=(spec.file.model or model) if spec.recall else None,
        )
        agent_file = spec.file
        if inline_agent_mcp(agent_file):
            # The same servers are in the task-aware ``servers`` resolver;
            # noeta's fixed ``agent_servers`` list would bypass the outsider
            # filter. Bare server names need no removal.
            extra = dict(agent_file.extra)
            extra["mcpServers"] = []
            agent_file = dataclasses.replace(agent_file, extra=extra)
        files.append(dataclasses.replace(agent_file, plugins=entries))
    try:
        agents = build_agents(
            files,
            model=model,
            plugins=dict.fromkeys(DISABLED_PLUGINS, False),
            extensions=[ext for _plugin, ext in extensions],
            made=made,
        )
    except (TypeError, ValueError, LookupError) as exc:
        raise ValueError(str(exc)) from exc
    return [
        dataclasses.replace(
            _within_reach(a, extensions, made, reach) if a.name in bots else a,
            effort=a.effort or cast("Any", effort),
            denied_tools=(*a.denied_tools, *NOT_FOR_BOTS),
        )
        for a in agents
    ]


def _secret_paths(secrets: Path, private_dirs: Sequence[Path] = ()) -> tuple[str, ...]:
    return tuple(sorted(_spellings(secrets).union(*(_spellings(d) for d in private_dirs))))


def sandbox_settings(
    memory_dir: Path, secrets: Path, private_dirs: Sequence[Path] = ()
) -> SandboxSettings:
    """The sandbox of an outsider conversation's shell: it writes its
    working directory and its agent's own ``memory/`` only, never reads the
    secrets file, and cannot be talked out of the sandbox."""
    return SandboxSettings(
        enabled=True,
        fail_if_unavailable=True,
        allow_unsandboxed=False,
        allow_write=(str(memory_dir),),
        # Not also in deny_write: its read-only bind would expose the file again.
        deny_read=_secret_paths(secrets, private_dirs),
        deny_env=secret_env(),
        allowed_domains=SANDBOX_DOMAINS,
    )


class OutsiderFence(Extension):
    """Loaded into every agent: in an outsider conversation the file tools
    write only in the working directory and the agent's ``memory/``, and no
    tool names the secrets file or a private directory (noeta's own fs
    fence and permission rules, asked per task). Owner-only conversations
    pass untouched."""

    name = "prakta_outsider_fence"

    def __init__(self, outsider: Callable[[Any], bool], deny: Callable[[], Sequence[str]]) -> None:
        self._outsider = outsider
        self._deny = deny
        self._fence: Any = registry.load(registry.PLUGINS, "fs")(block_writes_outside=True)
        self._rules: tuple[str, ...] = ()
        self._check: Any = None

    def _checker(self) -> Any:
        rules = tuple(self._deny())
        if self._check is None or rules != self._rules:
            self._rules = rules
            self._check = registry.load(registry.PLUGINS, "permissions")(deny=rules)
        return self._check

    async def before_tool(self, view: TaskView, call: ToolUse) -> Deny | None:
        if not self._outsider(view.state):
            return None
        fenced = await self._fence.before_tool(view, call)
        if isinstance(fenced, Deny):
            return fenced
        # Only its deny verdicts count: asks and allows stay the agent's own
        # permission plugin's.
        decision = await self._checker().decide(view, call)
        if decision.kind == "deny":
            return Deny(reason=decision.reason)
        return None


TurnEndSink = Callable[[TurnEnd], Awaitable[None]]
UsageSink = Callable[[ModelUse], Awaitable[None]]
MemorySink = Callable[[MemoryUse], Awaitable[None]]

#: File tools that read or change a memory file.
_MEMORY_TOOLS: Mapping[str, Literal["used", "written"]] = {
    "Read": "used",
    "Write": "written",
    "Edit": "written",
}

#: Core records carrying a model call's usage besides ``ModelReplied``:
#: dropped replies (``continue``, ``turn_done``) and side calls (``spent``).
USAGE_RECORDS = frozenset({"spent", "continue", "turn_done"})


def model_use(state: TaskState, recorded: Recorded, model: str) -> ModelUse | None:
    """The usage ``recorded`` carries, if it is a model call's."""
    event = recorded.event
    usage: Any = None
    kind = "reply"
    if isinstance(event, ModelReplied):
        usage, model = event.response.usage, event.response.model or model
    elif (
        isinstance(event, ExtensionRecorded)
        and event.extension == "core"
        and event.kind in USAGE_RECORDS
        and isinstance(event.data, dict)
    ):
        kind = event.kind
        model = str(event.data.get("model") or model)
        try:
            usage = msgspec.convert(event.data.get("usage"), Usage)
        except (msgspec.ValidationError, TypeError):
            return None
    if not isinstance(usage, Usage):
        return None
    return ModelUse(
        task_id=state.task_id,
        root_id=state.root_id or state.task_id,
        agent_id=agent_of(state),
        model=model,
        kind=kind,
        usage=usage,
        at=recorded.at,
    )


class HostHooks(Extension):
    """Loaded into every agent: passes the agent key, the outsider mark and
    the model and strength to child tasks and reports each turn's end, each
    model call's usage and each use of a memory file to the host."""

    name = "prakta_host"

    def __init__(
        self,
        on_turn_end: TurnEndSink,
        on_usage: UsageSink | None = None,
        outsider: Callable[[TaskState], bool] | None = None,
        runs_on: Callable[[TaskState], Mapping[str, str]] | None = None,
        on_memory: MemorySink | None = None,
        memory_dir: Callable[[str], Path | None] = lambda _agent: None,
    ) -> None:
        self._on_memory = on_memory
        self._memory_dir = memory_dir
        self._on_turn_end = on_turn_end
        self._on_usage = on_usage
        self._outsider = outsider
        self._runs_on = runs_on
        self._models: dict[str, str] = {}
        #: By task: which turn's end was reported last.
        self._ended: dict[str, int] = {}
        self._running: set[asyncio.Task[None]] = set()

    def inherit(self, state: TaskState) -> dict[str, Any]:
        out: dict[str, Any] = {AGENT_KEY: agent_of(state)}
        if self._outsider is not None and self._outsider(state):
            out[OUTSIDER_KEY] = True
        if self._runs_on is not None:
            # The built-in sub-agent types would run on the default model.
            out.update(self._runs_on(state))
        return out

    async def after_tool(self, view: TaskView, call: ToolUse, output: ToolOutput) -> ToolOutput:
        how = _MEMORY_TOOLS.get(call.name)
        path = call.input.get("file_path")
        if how is not None and isinstance(path, str) and not output.is_error:
            self._note_memory(view.state, [path], how)
        return output

    def _note_memory(
        self,
        state: TaskState,
        paths: Iterable[str],
        how: Literal["used", "written"],
        at: float = 0.0,
    ) -> None:
        agent_id = agent_of(state)
        directory = self._memory_dir(agent_id)
        if self._on_memory is None or directory is None:
            return
        named = [posixpath.split(posixpath.normpath(path)) for path in paths]
        files = tuple(file for folder, file in named if folder == str(directory))
        if files:
            use = MemoryUse(
                task_id=state.task_id,
                root_id=state.root_id or state.task_id,
                agent_id=agent_id,
                files=files,
                how=how,
                at=at,
            )
            self._background(self._deliver_report(self._on_memory, use, state.task_id))

    async def on_event(self, view: TaskView, recorded: Recorded) -> None:
        event = recorded.event
        state = view.state
        if (
            isinstance(event, ExtensionRecorded)
            and (event.extension, event.kind) == ("memory", "recalled")
            and isinstance(event.data, dict)
        ):
            self._note_memory(state, event.data.get("paths") or (), "used", recorded.at)
            return
        if isinstance(event, ModelCalled):
            self._models[state.task_id] = event.model
            return
        if self._on_usage is not None:
            use = model_use(state, recorded, self._models.get(state.task_id, ""))
            if use is not None:
                self._background(self._deliver_report(self._on_usage, use, state.task_id))
                return
        if isinstance(event, Waiting) and event.on != "input":
            return
        if not isinstance(event, Waiting | TaskEnded):
            return
        if isinstance(event, TaskEnded):
            self._models.pop(state.task_id, None)
            self._ended.pop(state.task_id, None)
        elif state.turn_seq == self._ended.get(state.task_id, 0):
            # It waits with no turn before it: for its first message, or again
            # after its settings changed.
            return
        else:
            self._ended[state.task_id] = state.turn_seq
        turn = TurnEnd(
            task_id=state.task_id,
            root_id=state.root_id or state.task_id,
            agent_id=agent_of(state),
            ended=isinstance(event, TaskEnded),
        )
        self._background(self._deliver_report(self._on_turn_end, turn, state.task_id))

    def _background(self, work: Coroutine[Any, Any, None]) -> None:
        # The runner must not wait on the host's work.
        task = asyncio.get_running_loop().create_task(work)
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _deliver_report(
        self, sink: Callable[[Any], Awaitable[None]], report: Any, task_id: str
    ) -> None:
        try:
            await sink(report)
        except Exception:
            log.exception("%s hook failed for task %s", type(report).__name__, task_id)

    async def drain(self) -> None:
        """Wait for the turn-end reports still running."""
        while self._running:
            # Not gather: for tasks that just ended it returns without giving
            # the loop a turn, so they would never leave the set.
            await asyncio.wait(self._running)


class ExecPolicy:
    """Where each task's tools run: noeta's local exec env on the main
    machine. A task of an outsider conversation runs in its agent's working
    directory inside the tight sandbox; every other task runs unsandboxed in
    its configured directory, with the OS user's own reach."""

    def __init__(
        self,
        *,
        work_dir: Path,
        secrets: Path,
        outsider: Callable[[TaskState], bool],
        memory_dir: Callable[[str], Path | None],
        private_dirs: Callable[[], Sequence[Path]] = tuple,
    ) -> None:
        self.work_dir = work_dir
        self.secrets = secrets
        self.outsider = outsider
        self.memory_dir = memory_dir
        self.private_dirs = private_dirs

    def cwd_for(self, agent_id: str) -> Path:
        return self.work_dir / agent_id

    def env_for(self, state: TaskState) -> LocalExecEnv:
        agent_id = agent_of(state)
        home = self.cwd_for(agent_id)
        home.mkdir(parents=True, exist_ok=True)
        if not self.outsider(state):
            cwd = state.config.get("cwd")
            return LocalExecEnv(str(cwd) if isinstance(cwd, str) and cwd else str(home))
        memory = self.memory_dir(agent_id)
        if memory is None:
            raise ValueError(f"agent {agent_id!r} is sandboxed but has no memory directory")
        return LocalExecEnv(
            str(home), sandbox=sandbox_settings(memory, self.secrets, self.private_dirs())
        )
