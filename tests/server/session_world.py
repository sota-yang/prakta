# ruff: noqa: RUF001
"""A running Prakta slice for the asks, sessions and things blocks' tests.

Real Postgres, a real noeta host (scripted model per agent), real routing,
things, asks and live; the workers, agents, plugins and projects blocks are
small fakes. ``start_worker`` stands in for the workers block's agent tool:
it records the start through things the way the real tool does.
"""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, cast

import psycopg
from noeta import Extension, ToolOutput, parse_agent_file, text_output
from noeta.testing import ScriptedProvider, reply

import prakta_sdk as sdk
from prakta.agents import AgentInfo
from prakta.asks import Asks
from prakta.db import Database
from prakta.live import Live
from prakta.models import Models
from prakta.noeta_host import AgentSpec, NoetaHost
from prakta.outputs import Outputs
from prakta.projects import ProjectError
from prakta.routing import Cause, Routing
from prakta.sessions import Sessions
from prakta.tasks import OPEN_TASK, Tasks, TaskTools
from prakta.things import Things
from prakta.usage import Usage

AGENTS = {
    "main": ("主 Bot", "violet"),
    "cs": ("relaydesk 客服", "teal"),
}
WORKERS = {"cc": ("Claude Code", "cc"), "codex": ("Codex", "codex")}


class Model(ScriptedProvider):
    """A scripted model that answers "ok" once its script runs out."""

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        if not self.steps:
            self.steps.append(reply("ok"))
        return await super().complete(request, on_delta)


class FakeAgents:
    def info(self, agent_id: str) -> AgentInfo:
        name, color = AGENTS[agent_id]
        return AgentInfo(
            id=agent_id,
            name=name,
            description="",
            color=color,
            icon=None,
            model=f"scripted-{agent_id}",
            effort=None,
            machine=None,
            mcp_servers=(),
            skills=(),
            is_owner_assistant=agent_id == "main",
            path=f"agents/{agent_id}/SOUL.md",
        )

    async def get_agent(self, agent_id: str) -> AgentInfo:
        if agent_id not in AGENTS:
            raise KeyError(agent_id)
        return self.info(agent_id)

    def deleted_agents(self) -> list[AgentInfo]:
        return []

    def paused(self, agent_id: str) -> bool:
        return False

    async def list_agents(self) -> list[AgentInfo]:
        return [self.info(a) for a in AGENTS]


class FakePlugins:
    def openers(self) -> list[dict[str, Any]]:
        return []

    async def list_installed(self, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def settings(self, name: str) -> dict[str, Any]:
        return {}

    async def secret(self, name: str, key: str) -> str:
        raise KeyError(key)

    def icon_for_worker(self, name: str) -> str | None:
        return None

    def title_for_worker(self, name: str) -> str | None:
        # Simulates a worker plugin whose manifest carries a display title.
        return {"cc": "Claude Code"}.get(name)

    def icon_for_channel(self, name: str) -> str | None:
        return None


class FakeProjects:
    """One active project with a live and an idle branch, one quiet project."""

    def __init__(self) -> None:
        #: The branches whose changes were counted again.
        self.counted: list[str] = []

    async def sync_branch_facts(self, branch_id: str) -> dict[str, Any]:
        self.counted.append(branch_id)
        return await self.get_branch(branch_id)

    async def list_projects(self, *, machine_id: str | None = None) -> list[dict[str, Any]]:
        return [
            {
                "id": "relaydesk",
                "machine_id": "dev",
                "tier": "active",
                "path": "/work/relaydesk",
                "default_branch": "main",
            },
            {"id": "noeta", "machine_id": "dev", "tier": "quiet"},
        ]

    async def get_project(self, project_id: str) -> dict[str, Any]:
        return next(p for p in await self.list_projects() if p["id"] == project_id)

    async def notes(self, project_id: str) -> str:
        return "改完要跑测试。" if project_id == "relaydesk" else ""

    async def list_branches(self, project_id: str) -> list[dict[str, Any]]:
        if project_id != "relaydesk":
            return []
        return [
            {"id": "relaydesk/fix-502", "project_id": "relaydesk", "name": "fix-502"},
            {
                "id": "relaydesk/old-idea",
                "project_id": "relaydesk",
                "name": "old-idea",
                "changes": {"added": "+3", "removed": "−1", "added_count": 3, "removed_count": 1},
            },
        ]

    async def get_branch(self, branch_id: str) -> dict[str, Any]:
        for branch in await self.list_branches(branch_id.partition("/")[0]):
            if branch["id"] == branch_id:
                return {"changes": None, **branch}
        raise ProjectError("not_found", f"no branch {branch_id}")

    async def main_checkout_row(self, project: dict[str, Any]) -> dict[str, Any]:
        name = str(project.get("default_branch") or "main")
        return {"id": f"{project['id']}/{name}", "name": name, "main_checkout": True}


class FakeChannel(sdk.Channel):
    def __init__(self, name: str) -> None:
        self.name = name
        self.sent: list[sdk.OutboundMessage] = []

    async def run(self, stop: Any) -> None:
        await stop.wait()

    async def send(self, msg: sdk.OutboundMessage) -> str:
        self.sent.append(msg)
        return f"{self.name}-out-{len(self.sent)}"


class FakeWorkers:
    """Worker sessions and their unified events, held in memory."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.records: dict[str, list[dict[str, Any]]] = {}
        self.answers: list[tuple[str, str, str]] = []
        self.sent: list[tuple[str, str]] = []

    def title_of(self, worker: str) -> str:
        return {"cc": "Claude Code"}.get(worker, worker)

    def add(self, session_id: str, **fields: Any) -> dict[str, Any]:
        now = datetime.now().astimezone()
        session = {
            "id": session_id,
            "run_id": f"run-{session_id}",
            "worker": "cc",
            "machine_id": "dev",
            "project_id": "relaydesk",
            "branch_id": "relaydesk/fix-502",
            "branch": "fix-502",
            "cwd": "/work/relaydesk/fix-502",
            "title": "fix-502",
            "model": "claude-opus-5-5",
            "effort": "high",
            "read_only": False,
            "state": "running",
            "state_text": "",
            "started_by": {"kind": "owner"},
            "conversation_id": None,
            "thing_id": None,
            "report": [],
            "final_text": "",
            "handed_back": False,
            "failure": None,
            "message": "",
            "started_at": now,
            "ended_at": None,
            "last_activity_at": now,
            **fields,
        }
        self.sessions[session_id] = session
        self.records.setdefault(session["run_id"], [])
        return session

    def emit(
        self, session_id: str, event: dict[str, Any], *, speaker: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        session = self.sessions[session_id]
        records = self.records[session["run_id"]]
        now = datetime.now().astimezone()
        record = {"seq": len(records) + 1, "at": now.isoformat(), "event": event}
        if speaker:
            record["speaker"] = speaker
        records.append(record)
        session["last_activity_at"] = now
        if event["type"] == "asked":
            session["state"] = "waiting"
        elif event["type"] == "ended":
            session["state"] = "failed" if event.get("failure") else "done"
            session["failure"] = event.get("failure")
            session["message"] = event.get("message", "")
            session["final_text"] = event.get("final_text", "")
            session["ended_at"] = now
        return record

    def set(self, session_id: str, **fields: Any) -> None:
        self.sessions[session_id].update(fields)

    async def list_sessions(
        self,
        *,
        project_id: str | None = None,
        state: str | None = None,
        conversation_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return [
            dict(s)
            for s in self.sessions.values()
            if (project_id is None or s["project_id"] == project_id)
            and (state is None or s["state"] == state)
            and (conversation_id is None or s["conversation_id"] == conversation_id)
        ]

    async def events(self, run_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
        return [r for r in self.records.get(run_id, []) if r["seq"] > after_seq]

    async def get_session(self, session_id: str) -> dict[str, Any]:
        try:
            return dict(self.sessions[session_id])
        except KeyError:
            raise KeyError(session_id) from None

    def ask_audience(self, session: dict[str, Any], ask: dict[str, Any]) -> str:
        return "agent" if session.get("conversation_id") else "owner"

    async def open_asks(self, session_id: str) -> list[dict[str, Any]]:
        session = await self.get_session(session_id)
        answered = {(run_id, ask_id) for run_id, ask_id, _ in self.answers}
        return [
            {
                "run_id": session["run_id"],
                "audience": self.ask_audience(session, record["event"]),
                **record["event"],
            }
            for record in self.records[session["run_id"]]
            if record["event"]["type"] == "asked"
            and (session["run_id"], record["event"]["ask_id"]) not in answered
        ]

    async def answer(self, run_id: str, ask_id: str, answer: str) -> None:
        self.answers.append((run_id, ask_id, answer))
        for session in self.sessions.values():
            if session["run_id"] == run_id and session["state"] == "waiting":
                session["state"] = "running"

    async def send(self, run_id: str, text: str, *, aside: str = "", **_: Any) -> None:
        self.sent.append((run_id, f"{text}\n\n({aside})" if aside else text))

    async def list_workers(self) -> list[dict[str, Any]]:
        return [{"id": k, "name": n, "icon": i} for k, (n, i) in WORKERS.items()]


class StartWorker:
    """The workers block's "start a worker" agent tool, faked."""

    name = "start_worker"
    description = "Start a coding worker in a branch."
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "brief": {"type": "string"},
            "worker": {"type": "string"},
            "read_only": {"type": "boolean"},
            "by_command": {"type": "boolean"},
        },
        "required": ["brief"],
    }
    read_only = False
    clearable = False

    def __init__(self, world: World) -> None:
        self.world = world

    async def run(self, input: dict[str, Any], ctx: Any) -> ToolOutput:
        world = self.world
        conversation = await world.routing.conversation(ctx.task_id)
        session_id = f"w{len(world.workers.sessions) + 1}"
        worker = str(input.get("worker") or "cc")
        world.workers.add(
            session_id,
            worker=worker,
            read_only=bool(input.get("read_only")),
            started_by={"kind": "agent", "id": conversation["agent_id"]},
            conversation_id=conversation["id"],
        )
        await world.things.record_start(
            session_id,
            {
                "kind": "conversation_turn",
                "task_id": ctx.task_id,
                # The command line knows the conversation, not the call.
                "call_id": "" if input.get("by_command") else ctx.call_id,
                "text": str(input["brief"]),
            },
        )
        world.started.append(session_id)
        return text_output(f"started {session_id}")


class WorldTools(Extension):
    name = "test_world_tools"

    def __init__(self, world: World) -> None:
        self._tools = [StartWorker(world)]

    def tools(self, view: Any) -> list[Any]:
        return list(self._tools)


@dataclasses.dataclass
class World:
    db: Database
    live: Live
    host: NoetaHost
    routing: Routing
    things: Things
    asks: Asks
    sessions: Sessions
    outputs: Outputs
    tasks: Tasks
    usage: Usage
    workers: FakeWorkers
    agents: FakeAgents
    channel: FakeChannel
    models: dict[str, Model]
    root: Path
    started: list[str] = dataclasses.field(default_factory=list)
    extra: dict[str, Any] = dataclasses.field(default_factory=dict)

    def script(self, agent: str, *steps: Any) -> None:
        self.models[agent].add(*steps)

    async def settle(self, timeout: float = 20.0) -> None:
        """Wait until every conversation's task is idle twice in a row."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        calm = 0
        while calm < 2:
            busy = False
            for conv in await self.routing.conversations():
                if not conv["current_task_id"]:
                    continue
                row = await self.host.client.get(conv["current_task_id"])
                idle = row.status == "ended" or (
                    row.status == "waiting"
                    and row.waiting_on in ("input", "question", "approval")
                    and row.inbox_read_seq >= row.inbox_seq
                )
                busy = busy or not idle
            calm = 0 if busy else calm + 1
            if loop.time() > deadline:
                raise TimeoutError("conversations did not settle")
            await asyncio.sleep(0.05)

    async def group_message(self, text: str, message_id: str, sender: str = "user1") -> None:
        await self.routing.inbound(
            sdk.InboundMessage(
                channel="bot",
                chat_id="g1",
                chat_title="relaydesk 用户群",
                chat_kind="group",
                sender_id=f"u-{sender}",
                sender_name=f"@{sender}",
                text=text,
                message_id=message_id,
                mentions_bot=True,
            )
        )

    async def hand_back(self, session_id: str, report: str) -> None:
        session = self.workers.sessions[session_id]
        await self.routing.deliver_report(
            session["conversation_id"], report, Cause("worker_session", ref=session_id)
        )
        session["handed_back"] = True


def make_spec(data: Path, agent_id: str) -> AgentSpec:
    home = data / "agents" / agent_id
    (home / "memory").mkdir(parents=True, exist_ok=True)
    (home / "skills").mkdir(exist_ok=True)
    (home / "memory" / "MEMORY.md").touch()
    name = AGENTS[agent_id][0]
    text = f"---\nname: {name}\nmodel: scripted-{agent_id}\n---\nYou are {agent_id}.\n"
    (home / "SOUL.md").write_text(text)
    parsed = parse_agent_file(text, source=str(home / "SOUL.md"), default_name=agent_id)
    return AgentSpec(
        id=agent_id,
        file=dataclasses.replace(parsed, name=agent_id),
        memory_dir=home / "memory",
        skill_dirs=(data / "skills", home / "skills"),
        user_md=data / "USER.md",
    )


@asynccontextmanager
async def running_world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    db = Database(database_url, min_size=1, max_size=6)
    await db.open()
    await db.migrate()
    data = tmp_path / "data"
    (data / "skills").mkdir(parents=True)
    (data / "USER.md").write_text("The owner likes short answers.\n")
    schema = f"noeta_t_{uuid.uuid4().hex[:10]}"
    host = NoetaHost(
        Database(database_url),
        cast(Models, None),
        schema=schema,
        secrets_path=tmp_path / "secrets.json",
        work_dir=tmp_path / "work",
        runtime_options={"spill_root": str(tmp_path / "spill"), "poll_interval": 0.05},
    )
    live = Live(db, reconnect_delay=0.05)
    await live.start()
    things = Things(db, live)
    agents = FakeAgents()
    routing = Routing(db, host, cast(Any, agents), cast(Any, FakePlugins()), things, live)
    workers = FakeWorkers()
    asks = Asks(db, host, cast(Any, workers), routing, live, things)
    asks.clock = lambda: datetime(2026, 1, 5, 12, 0)  # never in the quiet hours
    usage = Usage(db)
    outputs = Outputs(
        db,
        live,
        routing,
        cast(Any, workers),
        cast(Any, FakeProjects()),
        cast(Any, FakePlugins()),
        data_dir=data,
    )
    sessions = Sessions(
        db,
        host,
        cast(Any, workers),
        cast(Any, agents),
        cast(Any, FakeProjects()),
        things,
        asks,
        routing,
        usage,
        live,
        cast(Any, FakePlugins()),
        outputs,
        poll_interval=0.05,
    )
    tasks = Tasks(
        db, live, routing, things, sessions, outputs, cast(Any, FakeProjects()), cast(Any, workers)
    )
    channel = FakeChannel("bot")
    await routing.register_channel("bot", channel)
    models = {agent: Model() for agent in AGENTS}
    world = World(
        db,
        live,
        host,
        routing,
        things,
        asks,
        sessions,
        outputs,
        tasks,
        usage,
        workers,
        agents,
        channel,
        models,
        tmp_path,
    )
    host.register_extension(routing.agent_tools_extension)
    host.register_extension(asks.agent_tools_extension)
    host.register_extension(lambda: WorldTools(world))

    async def session_of(task_id: str) -> str:
        return str((await routing.conversation(task_id))["id"])

    task_tools = TaskTools(
        asks.create_action_ask, is_outsider=host.is_outsider, session_of=session_of
    )
    host.register_extension(lambda: task_tools)
    asks.register_action_applier(OPEN_TASK, tasks.open_approved)
    await routing.create_binding(
        {
            "channel": "bot",
            "chat_id": "g1",
            "chat_title": "relaydesk 用户群",
            "agent_id": "cs",
            "wake_mode": "all",
        }
    )
    try:
        yield world
    finally:
        await tasks.stop()
        await sessions.stop()
        await host.stop()
        await live.stop()
        await db.close()
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
            await admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')  # type: ignore[arg-type]


async def start_host(world: World) -> None:
    await world.host.start(
        agents=[make_spec(world.root / "data", a) for a in AGENTS],
        provider=lambda model: world.models[model.split("-", 1)[1]],
        default_model="scripted-main",
    )
