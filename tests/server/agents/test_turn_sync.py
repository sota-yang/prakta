"""An agent's own edits are committed when its turn ends (real noeta, test Postgres)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import psycopg
import pytest
from noeta.testing import ScriptedProvider, reply

from prakta.agents import Agents, FileCommit
from prakta.db import Database
from prakta.models import Models
from prakta.noeta_host import NoetaHost


@pytest.fixture
async def running(
    database_url: str, tmp_path: Path
) -> AsyncIterator[tuple[Agents, NoetaHost, ScriptedProvider]]:
    schema = f"noeta_t_{uuid.uuid4().hex[:10]}"
    host = NoetaHost(
        Database(database_url),
        cast(Models, None),
        schema=schema,
        secrets_path=tmp_path / "secrets.json",
        work_dir=tmp_path / "work",
        runtime_options={"spill_root": str(tmp_path / "spill")},
    )
    agents = Agents(Database(database_url), host, data_dir=tmp_path / "data")
    host.register_turn_end(agents.on_turn_end)
    await agents.initialize()
    provider = ScriptedProvider()
    await host.start(agents=await agents.specs(), provider=provider, default_model="scripted")
    try:
        yield agents, host, provider
    finally:
        await host.stop()
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as conn:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')  # type: ignore[arg-type]


async def committed(agents: Agents, path: str, count: int) -> list[FileCommit]:
    for _ in range(100):
        history = await agents.history(path)
        if len(history) >= count:
            return history
        await asyncio.sleep(0.1)
    raise AssertionError(f"no commit for {path}")


async def test_end_of_turn_commits_the_agents_edits(
    running: tuple[Agents, NoetaHost, ScriptedProvider],
) -> None:
    agents, host, provider = running
    note = agents.agent_dir("main") / "memory" / "owner-likes-tea.md"
    soul_path = agents.agent_dir("main") / "SOUL.md"
    soul_text = soul_path.read_text()
    provider.add(
        reply("", ("Write", {"file_path": str(note), "content": "The owner likes tea.\n"})),
        reply("", ("Read", {"file_path": str(soul_path)})),
        reply(
            "",
            ("Write", {"file_path": str(soul_path), "content": soul_text + "- 记得泡茶。\n"}),
        ),
        reply("noted"),
    )

    task_id = await host.create_task("main", "remember that I like tea")
    await host.wait(task_id, timeout=30)

    history = await committed(agents, "agents/main/memory/owner-likes-tea.md", 1)
    assert history[0].author == "main"
    assert set(history[0].files) == {
        "agents/main/memory/owner-likes-tea.md",
        "agents/main/SOUL.md",
    }
    assert (await agents.read_soul("main")).body.endswith("- 记得泡茶。\n")
    assert await host.agent_ids() == ["main"]
