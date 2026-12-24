"""Workers tests: real Postgres, real local subprocesses replaying recorded
engine transcripts; projects, things, routing and plugins are small fakes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

import prakta_sdk
from prakta.db import Database
from prakta.live import Live
from prakta.machines import MachineOffline
from prakta.projects import ProjectError
from prakta.usage import Usage
from prakta.workers import Workers
from prakta_sdk import (
    CheckResult,
    Machine,
    ModelInfo,
    Run,
    StreamJsonClient,
    StreamSpec,
    TerminalSession,
    Worker,
)
from prakta_sdk.testing import LocalMachine, replay_command, transcript


class ReplayWorker(Worker):
    """A stream-json worker whose engine replays the next queued transcript."""

    name = "replay"

    def __init__(self, tmp: Path) -> None:
        super().__init__()
        self.tmp = tmp
        self.queue: list[Path] = []
        self.started: list[dict[str, Any]] = []
        self.current = tmp / "current.wire.jsonl"
        #: What ``check`` reports the engine lists; empty as on an older one.
        self.listed: tuple[ModelInfo, ...] = ()

    def next_turn(self, path: Path) -> None:
        """What the engine replays when the session is resumed."""
        self.current.write_text(path.read_text())

    def models(self) -> Sequence[ModelInfo]:
        return (ModelInfo("fake-model", default=True),)

    async def check(self, machine: Machine) -> CheckResult:
        return CheckResult(installed=True, version="1.0", logged_in=True, models=self.listed)

    async def found(self, machine: Machine) -> Sequence[TerminalSession]:
        return (TerminalSession("term-1", machine.id, "/work"),)

    def spec(
        self,
        where: str,
        prompt: str = "",
        *,
        model: str = "",
        effort: str = "",
        read_only: bool = False,
    ) -> StreamSpec:
        path = self.queue.pop(0) if self.queue else transcript("cc-error-401")
        self.current.write_text(path.read_text())
        return StreamSpec(
            argv=replay_command(self.current),
            cwd=where,
            prompt=prompt,
            model=model,
            effort=effort,
            permission_mode="plan" if read_only else "auto",
        )

    async def start(
        self,
        machine: Machine,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None = None,
    ) -> Run:
        self.started.append(
            {
                "machine": machine,
                "where": where,
                "prompt": prompt,
                "model": model,
                "read_only": read_only,
            }
        )
        client = StreamJsonClient(machine, stop_wait=1.0)
        await client.start(
            self.spec(where, prompt, model=model, effort=effort or "", read_only=read_only)
        )
        return client

    async def attach(
        self,
        machine: Machine,
        run_id: str,
        after_line: int = 0,
        *,
        state: Mapping[str, Any] | None = None,
    ) -> Run:
        client = StreamJsonClient(machine, stop_wait=1.0)
        client._spec = self.spec("/")  # only used to relaunch on say()
        await client.attach(client._spec, state or {}, after_line)
        return client


class ServerMachine(LocalMachine):
    """With what a handle of the server's can do beyond the SDK's machine."""

    async def read_bytes(self, path: str) -> bytes:
        return Path(path).read_bytes()


class FakeMachines:
    def __init__(self, machine: LocalMachine) -> None:
        self.machine = machine
        self.away = False

    async def get(self, machine_id: str) -> LocalMachine:
        assert machine_id == self.machine.id
        if self.away:
            raise MachineOffline(f"machine {machine_id} is not connected")
        return self.machine

    async def wait_connection(self, machine_id: str, timeout: float | None = None) -> None:
        while self.away:
            await asyncio.sleep(0.02)

    def is_connected(self, machine_id: str) -> bool:
        return True

    async def list_machines(self) -> list[dict[str, Any]]:
        return [
            {"id": self.machine.id, "name": "laptop", "is_main": True},
            {"id": "m-2", "name": "build box", "is_main": False},
        ]


class FakeProjects:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.touched: list[tuple[str, bool]] = []
        self.synced: list[str] = []
        self.created: list[str] = []
        #: Workspace title each created branch was given.
        self.titles: dict[str, str] = {}
        #: Branch names get_branch does not know (they must be created).
        self.missing: set[str] = set()
        self.added: list[dict[str, Any]] = []
        self.scanned: list[str | None] = []

    async def create_project(self, spec: dict[str, Any]) -> dict[str, Any]:
        self.added.append(dict(spec))
        if spec.get("path") == "/taken":
            raise ProjectError("conflict", "/taken is already project old")
        name = spec.get("name") or "repo"
        return {
            "id": name,
            "path": spec.get("path") or f"/home/me/prakta-projects/{name}",
            "machine_id": spec.get("machine_id") or "local",
            "machine_name": "laptop",
            "default_branch": "main",
        }

    async def scan_candidates(self, machine_id: str | None = None) -> list[dict[str, Any]]:
        self.scanned.append(machine_id)
        return [
            {"path": "/home/me/old", "name": "old", "last_commit_at": "2025-01-02T00:00:00Z"},
            {"path": "/home/me/new", "name": "new", "last_commit_at": "2026-12-01T00:00:00Z"},
        ]

    async def get_project(self, project_id: str) -> dict[str, Any]:
        return {"id": project_id, "machine_id": "local", "path": str(self.root / project_id)}

    async def live_checkout_branch(self, project: dict[str, Any]) -> str:
        return str(project.get("default_branch") or "main")

    async def list_projects(self) -> list[dict[str, Any]]:
        return [{"id": "shop", "path": str(self.root / "shop"), "default_branch": "main"}]

    async def list_branches(self, project_id: str) -> list[dict[str, Any]]:
        return [{"name": "main"}, *({"name": n} for n in self.created)]

    async def get_branch(self, branch_id: str) -> dict[str, Any]:
        project, name = branch_id.split("/", 1)
        if name in self.missing and name not in self.created:
            raise ProjectError("not_found", f"no branch {branch_id}")
        path = self.root / "worktrees" / project / name
        path.mkdir(parents=True, exist_ok=True)
        return {"id": branch_id, "name": name, "worktree_path": str(path)}

    async def resolve_workspace(self, branch_id: str) -> dict[str, Any]:
        project, name = branch_id.split("/", 1)
        try:
            row = await self.get_branch(branch_id)
        except ProjectError:
            # No branch row: a default-branch ref is the owner checkout.
            return {
                "project_id": project,
                "name": name,
                "cwd": str(self.root / project),
                "main_checkout": name == "main",
            }
        return {
            "project_id": project,
            "name": name,
            "cwd": row["worktree_path"],
            "main_checkout": False,
        }

    async def create_branch(
        self, project_id: str, name: str, *, base: str | None = None, title: str = ""
    ) -> dict[str, Any]:
        self.created.append(name)
        self.titles[name] = title
        return await self.get_branch(f"{project_id}/{name}")

    async def sync_branch_facts(self, branch_id: str) -> dict[str, Any]:
        self.synced.append(branch_id)
        return {**await self.get_branch(branch_id), "head_sha": "c0ffee00" * 5, "dirty": False}

    async def touch_branch(self, branch_id: str, *, live: bool) -> dict[str, Any]:
        self.touched.append((branch_id, live))
        return {}


class FakeThings:
    def __init__(self) -> None:
        self.starts: list[tuple[str, dict[str, Any], str]] = []

    async def record_start(
        self, session_id: str, started_by: dict[str, Any], *, kind: str = "worker"
    ) -> str:
        self.starts.append((session_id, dict(started_by), kind))
        parent = started_by.get("session_id") or session_id
        return f"thing-of-{parent}"


@dataclass
class FakeRouting:
    reports: list[tuple[str, str, Any]] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)
    #: Whether conv-main has people other than the owner in it.
    outsider: bool = False
    place: str = "task"

    async def deliver_report(self, conversation_id: str, text: str, cause: Any) -> Any:
        self.reports.append((conversation_id, text, cause))
        return None

    async def note(self, conversation_id: str, text: str) -> None:
        self.notes.append((conversation_id, text))

    async def conversation(self, conversation_id: str) -> dict[str, Any]:
        return {"id": "conv-main", "agent_id": "main", "place_kind": self.place}

    def is_outsider(self, task: Any) -> bool:
        return self.outsider


class FakePlugins:
    """The built-in workers as the plugins block would make them."""

    def __init__(self) -> None:
        self.off: set[tuple[str, str]] = set()

    def bot_uses_worker(self, agent_id: str, worker: str) -> bool:
        return (agent_id, worker) not in self.off

    def title_for_worker(self, name: str) -> str | None:
        return {"replay": "Claude Code"}.get(name)

    async def workers(self) -> list[Any]:
        made = []
        for ep in entry_points(group=prakta_sdk.ENTRY_WORKERS):
            cls = ep.load()
            made.append(SimpleNamespace(plugin=ep.name, name=ep.name, worker=cls()))
        return made


@dataclass
class World:
    db: Database
    machine: LocalMachine
    projects: FakeProjects
    things: FakeThings
    routing: FakeRouting
    worker: ReplayWorker
    tmp: Path
    facades: list[Workers] = field(default_factory=list)

    def workers(self, data_dir: Path | None = None) -> Workers:
        facade = Workers(
            self.db,
            FakeMachines(self.machine),  # type: ignore[arg-type]
            self.projects,  # type: ignore[arg-type]
            FakePlugins(),  # type: ignore[arg-type]
            self.things,  # type: ignore[arg-type]
            Live(self.db),
            self.routing,  # type: ignore[arg-type]
            Usage(self.db),
            data_dir=data_dir,
        )
        facade.use_worker(self.worker)
        self.facades.append(facade)
        return facade

    def transcript(self, records: list[dict[str, Any]]) -> Path:
        path = self.tmp / f"t{len(list(self.tmp.glob('t*.wire.jsonl')))}.wire.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return path


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    database = Database(database_url, min_size=1, max_size=6)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@pytest.fixture
async def world(db: Database, tmp_path: Path) -> AsyncIterator[World]:
    machine = ServerMachine(tmp_path / "spool", home=str(tmp_path / "home"))
    w = World(
        db=db,
        machine=machine,
        projects=FakeProjects(tmp_path / "projects"),
        things=FakeThings(),
        routing=FakeRouting(),
        worker=ReplayWorker(tmp_path),
        tmp=tmp_path,
    )
    yield w
    for facade in w.facades:
        await facade.shutdown()
    for process in machine.processes.values():
        if process.running:
            await process.stop(grace=1)
