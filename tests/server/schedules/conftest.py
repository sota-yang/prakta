from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

import psycopg
import pytest

import prakta_sdk
from prakta.db import Database
from prakta.plugins import PluginEvent, PluginJob
from prakta.schedules import Schedules


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    """A freshly migrated schema ``prakta`` per test."""
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    database = Database(database_url, min_size=1, max_size=4)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: datetime(2026, 12, 16, 0, 30, tzinfo=UTC))

    def __call__(self) -> datetime:
        return self.now

    def set(self, text: str) -> None:
        self.now = datetime.fromisoformat(text).astimezone(UTC)


@dataclass
class FakeRouting:
    """Records scheduled deliveries; a schedule without a target session
    gets one session per schedule. Tasks opened land in the same record."""

    sent: list[dict[str, Any]] = field(default_factory=list)
    on_hold: set[str] = field(default_factory=set)

    def paused(self, agent_id: str) -> bool:
        return agent_id in self.on_hold

    async def deliver_scheduled(self, **kwargs: Any) -> dict[str, Any]:
        self.sent.append(kwargs)
        return {"session_id": kwargs["session_id"] or f"job-{kwargs['schedule_id']}"}

    async def open(self, text: str, **kwargs: Any) -> dict[str, Any]:
        self.sent.append({"text": text, **kwargs})
        return {"id": f"task-{len(self.sent)}"}


@dataclass
class FakePlugins:
    """The plugins block surface schedules uses: jobs, one job, a context,
    whether a plugin is installed, and change listeners."""

    active: dict[tuple[str, str], prakta_sdk.Job] = field(default_factory=dict)
    installed: set[str] = field(default_factory=set)
    listeners: list[Callable[[], Awaitable[None]]] = field(default_factory=list)
    event_listeners: list[Callable[[PluginEvent], Awaitable[None]]] = field(default_factory=list)
    reported: list[dict[str, Any]] = field(default_factory=list)

    def add(self, plugin: str, job: prakta_sdk.Job) -> None:
        self.active[(plugin, job.name)] = job
        self.installed.add(plugin)

    def on_change(self, callback: Callable[[], Awaitable[None]]) -> None:
        self.listeners.append(callback)

    def on_event(self, callback: Callable[[PluginEvent], Awaitable[None]]) -> None:
        self.event_listeners.append(callback)

    def events(self) -> list[dict[str, Any]]:
        return self.reported

    async def report(self, event_id: str, key: str, text: str = "", **data: Any) -> None:
        plugin, event = event_id.split(".")
        for callback in self.event_listeners:
            await callback(PluginEvent(plugin, event, key, text, data))

    async def changed(self) -> None:
        for callback in self.listeners:
            await callback()

    async def jobs(self) -> list[PluginJob]:
        return [
            PluginJob(plugin, name, job.title or name, job.default_schedule, job)
            for (plugin, name), job in self.active.items()
        ]

    def job(self, plugin: str, name: str) -> prakta_sdk.Job | None:
        return self.active.get((plugin, name))

    def context(self, plugin: str) -> prakta_sdk.PluginContext:
        return prakta_sdk.PluginContext(name=plugin, settings={"prompt": f"{plugin} prompt"})

    async def get(self, name: str) -> dict[str, Any]:
        if name not in self.installed:
            raise KeyError(name)
        return {"id": name}


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def routing() -> FakeRouting:
    return FakeRouting()


@pytest.fixture
def plugins() -> FakePlugins:
    return FakePlugins()


@pytest.fixture
async def schedules(
    db: Database, routing: FakeRouting, plugins: FakePlugins, clock: Clock
) -> AsyncIterator[Schedules]:
    made = Schedules(
        db,
        cast(Any, routing),
        cast(Any, plugins),
        cast(Any, routing),
        clock=clock,
        timezone="Asia/Shanghai",
        tick_seconds=0.01,
    )
    yield made
    await made.stop()
