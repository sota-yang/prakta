"""Routing tests run against real Postgres and a real noeta LocalApp.

The noeta host, agents, plugins and things blocks are small fakes: the
noeta host fake embeds a LocalApp on sqlite with one scripted model per
agent, the agents' extension list being routing's own extension plus a
``hold`` tool that keeps a turn open until a test releases it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import noeta
import psycopg
import pytest
from noeta import Agent, Extension, LocalApp, ToolOutput, text_output
from noeta.testing import ScriptedProvider, reply

import prakta_sdk as sdk
from prakta.db import Database
from prakta.routing import Routing

AGENTS = ("main", "cs", "work", "review")


class FakeAgents:
    def __init__(self) -> None:
        self.on_hold: set[str] = set()

    def paused(self, agent_id: str) -> bool:
        return agent_id in self.on_hold

    async def get_agent(self, agent_id: str) -> dict[str, Any]:
        if agent_id not in AGENTS:
            raise KeyError(agent_id)
        return {"id": agent_id}


class FakeThings:
    def __init__(self) -> None:
        self.causes: list[dict[str, Any]] = []
        #: Conversations with a Worker that has not reported yet.
        self.awaiting: set[str] = set()

    async def awaits_worker(self, session_id: str, *, since: datetime) -> bool:
        return session_id in self.awaiting

    async def record_cause(self, **kw: Any) -> str:
        self.causes.append(kw)
        return str(len(self.causes))


class FakePlugins:
    def __init__(self) -> None:
        self.stored_settings: dict[str, dict[str, Any]] = {}
        self.secrets: dict[tuple[str, str], str] = {}

    async def settings(self, name: str) -> dict[str, Any]:
        return self.stored_settings.get(name, {})

    async def secret(self, name: str, key: str) -> str:
        return self.secrets[(name, key)]


class Model(ScriptedProvider):
    """A scripted model that answers "ok" once its script runs out."""

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        if not self.steps:
            self.steps.append(reply("ok"))
        return await super().complete(request, on_delta)

    def last_user_text(self) -> str:
        return self.requests[-1].messages[-1].text if self.requests else ""

    def seen(self) -> str:
        """Every user-side text the model was sent, joined."""
        return "\n".join(m.text for r in self.requests for m in r.messages if m.role == "user")


class Hold:
    """A tool that keeps the turn open until :meth:`release`."""

    name = "hold"
    description = "Wait."
    input_schema: dict[str, Any] = {"type": "object", "properties": {}}  # noqa: RUF012
    read_only = False
    clearable = False

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    def release(self) -> None:
        self.gate.set()

    async def run(self, input: dict[str, Any], ctx: Any) -> ToolOutput:
        self.entered.set()
        await self.gate.wait()
        return text_output("released")


class HoldExtension(Extension):
    name = "test_hold"

    def __init__(self, hold: Hold) -> None:
        self.hold = hold

    def tools(self, view: Any) -> list[Any]:
        return [self.hold]


class NoetaHostFake:
    """The slice of the noeta_host facade routing uses, over a real LocalApp."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.models = {agent: Model() for agent in AGENTS}
        self.sends: list[tuple[str, str, str]] = []
        self.hold = Hold()
        self.app: Any = None
        self.outside: set[str] = set()

    async def start(self, extension: Any) -> None:
        agents = [
            Agent(
                name=agent,
                model=f"scripted-{agent}",
                extensions=(extension, HoldExtension(self.hold)),
            )
            for agent in AGENTS
        ]
        store = noeta.store(f"sqlite:///{self.path}/noeta.db")
        self.app = LocalApp(store, agents, lambda model: self.models[model.split("-", 1)[1]])
        await self.app.start()

    async def stop(self) -> None:
        await self.app.stop()

    async def create_task(
        self,
        agent: str,
        input: str | None = None,
        *,
        task_id: str | None = None,
        config: dict[str, Any] | None = None,
        **kw: Any,
    ) -> str:
        return await self.app.client.create(agent, input, task_id=task_id, config=config, **kw)

    async def send(
        self, task_id: str, text: str, *, when: str = "next_turn", dedupe_key: str | None = None
    ) -> int:
        self.sends.append((task_id, text, when))
        return await self.app.client.send(task_id, text, when=when, dedupe_key=dedupe_key)

    async def task_row(self, task_id: str) -> Any:
        return await self.app.client.get(task_id)

    async def cancel(self, task_id: str, reason: str = "cancelled") -> None:
        await self.app.client.cancel(task_id, reason)

    def mark_outsider(self, *conversation_ids: str) -> None:
        self.outside.update(conversation_ids)

    def is_outsider(self, task: Any) -> bool:
        """By conversation or task id, or a tool context's root task."""
        if not isinstance(task, str):
            task = getattr(task, "root_id", "") or getattr(task, "task_id", "")
        return task.split(".", 1)[0] in self.outside

    async def events(self, task_id: str) -> list[Any]:
        return await self.app.client.events(task_id)


class FakeChannel(sdk.Channel):
    def __init__(
        self,
        name: str,
        *,
        reply_to: bool = False,
        mentions: bool = False,
        owner_account: bool = False,
    ) -> None:
        self.name = name
        self.supports_reply_to = reply_to
        self.supports_mentions = mentions
        self.owner_account = owner_account
        self.sent: list[sdk.OutboundMessage] = []

    async def run(self, stop: Any) -> None:
        await stop.wait()

    async def send(self, msg: sdk.OutboundMessage) -> str:
        self.sent.append(msg)
        return f"{self.name}-out-{len(self.sent)}"


@dataclass
class World:
    routing: Routing
    noeta: NoetaHostFake
    things: FakeThings
    plugins: FakePlugins
    channels: dict[str, FakeChannel] = field(default_factory=dict)

    def model(self, agent: str) -> Model:
        return self.noeta.models[agent]

    def script(self, agent: str, *steps: Any) -> None:
        self.noeta.models[agent].add(*steps)

    def msg(self, text: str, message_id: str, **kw: Any) -> sdk.InboundMessage:
        """A group message in chat ``g1`` of channel ``bot`` by default."""
        fields: dict[str, Any] = {
            "channel": "bot",
            "chat_id": "g1",
            "chat_title": "Users",
            "chat_kind": "group",
            "sender_id": "u-user1",
            "sender_name": "user1",
            "text": text,
            "message_id": message_id,
            **kw,
        }
        return sdk.InboundMessage(**fields)

    async def settle(self, timeout: float = 10.0) -> None:
        """Wait until every conversation's task is idle (twice in a row, so
        answers between agents have landed too)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        calm = 0
        while calm < 2:
            busy = False
            for conv in await self.routing.conversations():
                if not conv["current_task_id"]:
                    continue
                row = await self.noeta.task_row(conv["current_task_id"])
                idle = row.status == "ended" or (
                    row.status == "waiting"
                    and row.waiting_on == "input"
                    and row.inbox_read_seq >= row.inbox_seq
                )
                busy = busy or not idle
            calm = 0 if busy else calm + 1
            if loop.time() > deadline:
                raise TimeoutError("conversations did not settle")
            await asyncio.sleep(0.05)

    async def task_events(self, conversation_id: str) -> list[Any]:
        conv = await self.routing.conversation(conversation_id)
        return await self.noeta.events(conv["current_task_id"])


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    async with await psycopg.AsyncConnection.connect(database_url) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.commit()
    database = Database(database_url, min_size=1, max_size=4)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@pytest.fixture
async def world(db: Database, tmp_path: Path) -> AsyncIterator[World]:
    host = NoetaHostFake(tmp_path)
    things = FakeThings()
    plugins = FakePlugins()
    routing = Routing(
        db,
        cast(Any, host),
        cast(Any, FakeAgents()),
        cast(Any, plugins),
        cast(Any, things),
        cast(Any, None),
    )
    channels = {
        "bot": FakeChannel("bot", reply_to=True, mentions=True),
        "plain": FakeChannel("plain"),
        "bot_own": FakeChannel("bot_own", owner_account=True),
    }
    for name, channel in channels.items():
        await routing.register_channel(name, channel)
    await host.start(routing.agent_tools_extension())
    try:
        yield World(routing, host, things, plugins, channels)
    finally:
        host.hold.release()
        await host.stop()
