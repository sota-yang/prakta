"""Agent specs as noeta agents, with Prakta's per-conversation policy.

Every agent runs Prakta's plugin list, whatever its ``SOUL.md`` names: the
policy below must hold even after an agent rewrites its own file. Its other
agent-file fields (``skills``, ``mcpServers``, ``hooks``, ...) still reach
their plugins. Inline and plugin MCP servers additionally pass through the
conversation's audience filter before noeta receives their credentials.

Restrictions follow the conversation, not the agent: a task of a
conversation with people other than the owner (an outsider conversation)
sees of this machine what :class:`Sight` names and the system's own
directories, in its shell and with its file tools; every other task has the
owner's own reach. One agent definition serves both: :class:`ExecPolicy` and
:class:`OutsiderFence` decide per task.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import os
import posixpath
import re
import sys
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

import msgspec
from noeta import Agent, Deny, Extension, TaskState, TaskView, ToolUse
from noeta.agents.agent_files import AgentFile, PluginEntry, build_agents
from noeta.backends.execenvs.local import LocalExecEnv
from noeta.backends.execenvs.sandbox_plan import HOME_ALLOW_READ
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
from noeta.plugins.memory import Memory
from noeta.plugins.shell.job_logs import worker_dir
from noeta.plugins.skills import Skills
from noeta.plugins.skills.registry import SkillRegistry
from noeta.toolkit.paths import file_name_part, noeta_home, project_dir
from noeta.toolkit.sandbox import SandboxSettings
from noeta.toolkit.tools import task_spill_dir

from prakta.config import CONVERSATION_ENV, home_dir, received_dir

from .fenced_env import FencedEnv
from .values import EVERYTHING, AgentSpec, MemoryUse, ModelUse, Reach, TurnEnd

log = logging.getLogger("prakta.noeta_host")

#: Task config key naming the Prakta agent a task runs for.
AGENT_KEY = "prakta_agent"
#: Task config key set on the tasks of an outsider conversation.
OUTSIDER_KEY = "prakta_outsider"

#: Plugins no Prakta agent runs: Prakta's schedules block owns scheduling.
DISABLED_PLUGINS = ("schedule",)

#: The first line of a Bot whose file has no ``identity``; noeta's own names
#: noeta.
IDENTITY = "You are a Bot in Prakta: an assistant that works for one owner."

#: Hosts a sandboxed shell's commands may reach: every public host (local
#: and metadata addresses stay refused by the sandbox's filter).
SANDBOX_DOMAINS = ("*",)


def transcripts() -> Path:
    """Where a conversation is written out whole when it is summarised, for its
    Bot to look things up; noeta's own home is shown to every sandbox."""
    return home_dir() / "transcripts"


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
    """The conversation a shell command belongs to, in a continuation segment
    too."""
    root = getattr(ctx, "root_id", "") or getattr(ctx, "task_id", "")
    if not isinstance(root, str) or not root:
        return {}
    return {CONVERSATION_ENV: conversation_of(root)}


def is_outsider(task: Any, conversations: frozenset[str] | set[str]) -> bool:
    """Whether ``task`` runs in one of the outsider ``conversations``.
    ``task`` is a noeta ``TaskState`` or ``TaskView``, a ``ToolContext``, or
    a task id."""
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


#: What a sandboxed shell sees at the top of the machine; the rest there is
#: somebody's: homes, disks, temporary and running state.
SYSTEM_DIRS = frozenset(
    {"bin", "dev", "etc", "lib", "lib32", "lib64", "libx32"}
    | {"nix", "opt", "proc", "sbin", "snap", "sys", "usr"}
)
#: A Mac's own directories lie side by side with people's.
MAC_PRIVATE = ("/Users", "/Volumes", "/private/tmp")


def private_places() -> tuple[str, ...]:
    """The directories of this machine that hold more than the system."""
    home = os.path.realpath(Path.home())
    if sys.platform == "darwin":
        return (home, *MAC_PRIVATE)
    with os.scandir("/") as top:
        dirs = [e.path for e in top if e.is_dir(follow_symlinks=False)]
    return (home, *sorted(d for d in dirs if d.strip("/") not in SYSTEM_DIRS))


@dataclasses.dataclass(frozen=True)
class Sight:
    """What an outsider conversation sees besides the system: its working
    ``folder``, its Bot's ``memory``, what of its own was too ``long`` to show,
    and ``readable`` (its Bot's skills, and of its own the files people sent it
    and what was summarised). A command writes only the folder: noeta reads the
    memory by itself and would follow a link left there."""

    folder: str
    memory: str
    long: str
    readable: tuple[str, ...]

    def covers(self, path: str) -> bool:
        real = os.path.realpath(path)
        roots = map(os.path.realpath, (self.folder, self.memory, self.long, *self.readable))
        return _is_output(real) or any(
            real == root or real.startswith(f"{root}/") for root in roots
        )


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
    today: Callable[[], str] | None = None,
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
        ("environment", {"today": today}),
        ("todos", {}),
        ("subtasks", {}),
        ("ask_user", {}),
        ("web", {}),
        ("mcp", {"servers": mcp_servers}),
        ("empty_reply", {}),
        ("compaction", {"home": str(transcripts())}),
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


class OwnMemory(Memory):
    """The memory plugin of one Bot. noeta carries the memory directory over
    to a conversation that goes on; here another Bot may go on with it, and it
    keeps its own."""

    def __init__(self, base: Memory) -> None:
        super().__init__(directory=base.directory, recall_model=base.recall_model)

    def continue_state(self, state: Any) -> Any:
        carried = super().continue_state(state)
        if isinstance(carried, dict) and carried.get("dir"):
            return {**carried, "dir": self.directory}
        return carried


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


_WORKER = "Not in Prakta: changing code is a Worker's job, on a branch of its own."
_SHARED = "Not in Prakta: a piece of work for somebody else is a task or a Worker."
#: noeta's tools no Bot is offered: Prakta has its own for the same, or no use
#: for them. The text answers a model that calls one all the same.
NOT_FOR_BOTS = {
    "Agent": _SHARED,
    "SendMessage": _SHARED,
    "ListAgents": _SHARED,
    "EnterWorktree": _WORKER,
    "ExitWorktree": _WORKER,
    "AskUserQuestion": "Not in Prakta: ask with ask_owner.",
    "Monitor": "Not in Prakta: run the command in the background and read what it writes.",
    "NotebookEdit": "Not in Prakta: a notebook is JSON; change it with Edit.",
}
#: Loads tools that are announced by name only. Refused, all are sent whole:
#: right for a handful, not for the many of an MCP server.
TOOL_SEARCH = "ToolSearch"


class ToolGate(Extension):
    """Loaded into every agent. Withholds what no Bot is to use, and the tools
    of plugins its Bot does not use."""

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
    """A Bot's agent with its own memory and without what the owner switched
    off for it."""
    unused = {id(e) for plugin, e in extensions if plugin and not reach.uses(agent.name, plugin)}
    off = frozenset(reach.skills_off(agent.name))
    kept: list[Extension] = []
    for ext in agent.extensions:
        if id(ext) in unused:
            ext = made.setdefault((SwitchedOff, id(ext)), SwitchedOff(ext))
        elif off and type(ext) is Skills:
            ext = made.setdefault((SwitchedSkills, id(ext), off), SwitchedSkills(ext, off))
        elif type(ext) is Memory:
            ext = made.setdefault((OwnMemory, id(ext)), OwnMemory(ext))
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
    today: Callable[[], str] | None = None,
) -> list[Agent]:
    """noeta agents for ``specs``, each within its ``reach``. ``model`` and
    ``effort`` are for those whose file names none. ``extensions`` pair each
    extension with the plugin it comes from (empty: Prakta itself). ``today``
    is the owner's date. Raises ``ValueError`` when one cannot be built (a bad
    plugin argument its file implies)."""
    files = []
    searched = set()
    for spec in specs:
        if spec.file.name != spec.id:
            raise ValueError(f"agent {spec.id!r}: its noeta name is {spec.file.name!r}")
        inline = inline_agent_mcp(spec.file)
        entries = plugin_entries(
            spec,
            plugin_skills=plugin_skills,
            plugin_mcp=plugin_mcp,
            agent_mcp=inline,
            outsider=outsider,
            reach=reach,
            recall_model=(spec.file.model or model) if spec.recall else None,
            today=today,
        )
        agent_file = dataclasses.replace(
            spec.file, identity=spec.file.identity or IDENTITY, plugins=entries
        )
        if inline or _bot_mcp(spec, plugin_mcp or {}, reach):
            searched.add(spec.id)
        if inline:
            # The same servers are in the task-aware ``servers`` resolver;
            # noeta's fixed ``agent_servers`` list would bypass the outsider
            # filter. Bare server names need no removal.
            extra = dict(agent_file.extra)
            extra["mcpServers"] = []
            agent_file = dataclasses.replace(agent_file, extra=extra)
        files.append(agent_file)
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
            _within_reach(a, extensions, made, reach),
            effort=a.effort or cast("Any", effort),
            denied_tools=(
                *a.denied_tools,
                *NOT_FOR_BOTS,
                *(() if a.name in searched else (TOOL_SEARCH,)),
            ),
        )
        for a in agents
    ]


class ClosedSandbox(SandboxSettings):
    """noeta shows parts of its own home to a sandboxed command whatever is
    hidden; here they are the owner's sessions."""

    def resolve(self, path: str, base: str | None = None) -> str:
        found = super().resolve(path, base)
        shown = {str(noeta_home() / name) for name in HOME_ALLOW_READ}
        return "/nonexistent" if found in shown else found


def sandbox_settings(sight: Sight, private: Sequence[Path] = ()) -> SandboxSettings:
    """The sandbox of an outsider conversation's shell. ``private`` stays
    hidden wherever it is."""
    return ClosedSandbox(
        enabled=True,
        fail_if_unavailable=True,
        allow_unsandboxed=False,
        allow_write=(sight.folder,),
        allow_read=(sight.memory, sight.long, *sight.readable),
        # Not also in deny_write: its read-only bind would expose a file again.
        deny_read=(*private_places(), *map(str, private)),
        deny_env=secret_env(),
        allowed_domains=SANDBOX_DOMAINS,
    )


class OutsiderFence(Extension):
    """Loaded into every agent: in an outsider conversation the file tools
    write only in the working directory and the agent's ``memory/``, and read
    what the conversation sees. A file named in a message with ``@`` is asked
    for here too."""

    name = "prakta_outsider_fence"

    def __init__(
        self, outsider: Callable[[Any], bool], sight: Callable[[TaskState], Sight]
    ) -> None:
        self._outsider = outsider
        self._sight = sight
        self._fence: Any = registry.load(registry.PLUGINS, "fs")(block_writes_outside=True)

    async def before_tool(self, view: TaskView, call: ToolUse) -> Deny | None:
        if not self._outsider(view.state):
            return None
        fenced = await self._fence.before_tool(view, call)
        if isinstance(fenced, Deny):
            return fenced
        path = call.input.get("file_path")
        if call.name != "Read" or not isinstance(path, str):
            return None
        if self._sight(view.state).covers(os.path.join(view.cwd or "/", path)):
            return None
        return Deny(
            reason=f"{path} is not there. With other people in the conversation you see your "
            "working folder, your memory and your skills."
        )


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
    """Loaded into every agent: reports each turn's end, each model call's
    usage and each use of a memory file to the host."""

    name = "prakta_host"

    def __init__(
        self,
        on_turn_end: TurnEndSink,
        on_usage: UsageSink | None = None,
        on_memory: MemorySink | None = None,
        memory_dir: Callable[[str], Path | None] = lambda _agent: None,
    ) -> None:
        self._on_memory = on_memory
        self._memory_dir = memory_dir
        self._on_turn_end = on_turn_end
        self._on_usage = on_usage
        self._models: dict[str, str] = {}
        #: By task: which turn's end was reported last.
        self._ended: dict[str, int] = {}
        self._running: set[asyncio.Task[None]] = set()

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
        outsider: Callable[[TaskState], bool],
        memory_dir: Callable[[str], Path | None],
        skill_dirs: Callable[[str], Sequence[str]],
        spill_root: Callable[[], str],
        private: Callable[[], Sequence[Path]],
    ) -> None:
        self.work_dir = work_dir
        self.outsider = outsider
        self.memory_dir = memory_dir
        self.skill_dirs = skill_dirs
        self.spill_root = spill_root
        self.private = private

    def cwd_for(self, agent_id: str) -> Path:
        return self.work_dir / agent_id

    def sight(self, state: TaskState) -> Sight:
        agent_id = agent_of(state)
        memory = self.memory_dir(agent_id)
        if memory is None:
            raise ValueError(f"agent {agent_id!r} is sandboxed but has no memory directory")
        cwd = str(self.cwd_for(agent_id))
        written = project_dir(cwd, transcripts()) / f"{file_name_part(state.task_id, 'task')}.jsonl"
        return Sight(
            folder=cwd,
            memory=str(memory),
            long=task_spill_dir(self.spill_root(), state.task_id),
            readable=(
                *self.skill_dirs(agent_id),
                str(received_dir() / conversation_of(state.task_id)),
                str(written),
            ),
        )

    def env_for(self, state: TaskState) -> LocalExecEnv:
        home = self.cwd_for(agent_of(state))
        home.mkdir(parents=True, exist_ok=True)
        if not self.outsider(state):
            cwd = state.config.get("cwd")
            return LocalExecEnv(str(cwd) if isinstance(cwd, str) and cwd else str(home))
        sight = self.sight(state)
        return FencedEnv(
            str(home),
            sees=sight.covers,
            writes=(sight.folder, sight.memory, sight.long),
            sandbox=sandbox_settings(sight, self.private()),
            conversation=conversation_of(state.task_id),
        )


def _is_output(path: str) -> bool:
    """Whether noeta writes what a command prints there. The folder holds every
    conversation's, under names nobody can guess, and no sandbox shows it."""
    folder = Path(path).parent
    return folder.name == worker_dir() and folder.parent.name == f"noeta-background-{os.getuid()}"
