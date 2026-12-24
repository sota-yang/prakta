"""Pausing, copying and deleting Bots: their files, their record and what the
other blocks are told."""

from __future__ import annotations

import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import psycopg
import pytest

from prakta.agents import AgentExists, Agents
from prakta.db import Database
from prakta.models import Models
from prakta.noeta_host import NoetaHost


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    db = Database(database_url)
    await db.open()
    await db.migrate()
    yield db
    await db.close()


@pytest.fixture
async def made(db: Database, tmp_path: Path) -> Agents:
    return await started(db, tmp_path)


async def started(db: Database, root: Path) -> Agents:
    host = NoetaHost(
        db, cast(Models, None), secrets_path=root / "secrets.json", work_dir=root / "work"
    )
    agents = Agents(db, host, data_dir=root / "data")
    await agents.load_records()
    await agents.initialize()
    return agents


async def test_a_copy_has_the_files_and_a_name_of_its_own(made: Agents) -> None:
    told: list[tuple[str, str]] = []

    async def copied(source: str, target: str) -> None:
        told.append((source, target))
        assert not made.agent_dir(target).exists()

    made.register_copy(copied)
    await made.create_agent("cs", name="客服", body="Be brief.\n", color="teal")
    await made.write_file("agents/cs/memory/tea.md", "tea\n")
    skill = made.agent_dir("cs") / "skills" / "draw"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# draw\n")
    (skill / "logo.png").write_bytes(b"\x89PNG\xff\x00")

    copy = await made.copy_agent("cs")
    again = await made.copy_agent(copy.id)
    assert (copy.id, copy.name, again.id, again.name) == ("cs-2", "客服 2", "cs-3", "客服 3")
    assert told == [("cs", "cs-2"), ("cs-2", "cs-3")]
    assert copy.color != "teal" and copy.skills == ("draw",)
    assert (await made.read_soul("cs-2")).body == "Be brief.\n"
    home = made.agent_dir("cs-2")
    assert (home / "memory" / "tea.md").read_text() == "tea\n"
    assert (home / "skills" / "draw" / "logo.png").read_bytes() == b"\x89PNG\xff\x00"
    assert set(await made.noeta_host.agent_ids()) == {"main", "cs", "cs-2", "cs-3"}
    assert await made.repo.changed(["agents/cs-2"]) == []

    main = await made.copy_agent("main", name="  another ")
    assert (main.id, main.name, main.is_owner_assistant) == ("main-2", "another", False)
    with pytest.raises(KeyError):
        await made.copy_agent("nobody")


async def test_a_copy_that_fails_leaves_nothing(
    made: Agents, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept: set[str] = set()

    async def copied(_: str, target: str) -> None:
        kept.add(target)

    async def deleted(target: str) -> None:
        kept.discard(target)

    made.register_copy(copied)
    made.register_delete(deleted)
    await made.create_agent("cs", name="客服", body="Be brief.\n")
    with monkeypatch.context() as patched:
        patched.setattr(made.repo, "commit", AsyncMock(side_effect=OSError("disk full")))
        with pytest.raises(OSError):
            await made.copy_agent("cs")
    assert kept == set() and not made.agent_dir("cs-2").exists()
    assert (await made.copy_agent("cs")).id == "cs-2"
    assert kept == {"cs-2"}


async def test_pausing_is_kept_by_the_server(made: Agents, db: Database, tmp_path: Path) -> None:
    await made.create_agent("cs", name="cs")
    assert (await made.set_paused("cs", True)).paused and made.paused("cs")
    restarted = await started(db, tmp_path)
    assert restarted.paused("cs")
    assert not (await restarted.set_paused("cs", False)).paused
    with pytest.raises(ValueError):
        await made.set_paused("main", True)


async def test_deleting_leaves_a_name_and_history(
    made: Agents, db: Database, tmp_path: Path
) -> None:
    await made.create_agent("cs", name="客服", color="teal")
    await made.set_paused("cs", True)
    (made.agent_dir("cs") / "memory" / "late.md").write_text("not committed yet\n")
    told: list[str] = []

    async def fails_once(agent_id: str) -> None:
        told.append(agent_id)
        if len(told) == 1:
            raise RuntimeError("no")

    made.register_delete(fails_once)
    with pytest.raises(RuntimeError):
        await made.delete_agent("cs")
    assert (await made.get_agent("cs")).name == "客服"  # nothing is gone yet
    await made.delete_agent("cs")
    with pytest.raises(KeyError):
        await made.get_agent("cs")
    assert not made.agent_dir("cs").exists()
    assert await made.noeta_host.agent_ids() == ["main"]

    for agents in (made, await started(db, tmp_path)):
        [former] = agents.deleted_agents()
        assert (former.id, former.name, former.color) == ("cs", "客服", "teal")
        assert former.deleted and not agents.paused("cs")
        # Its conversations are named by its id, so no other Bot gets it.
        assert agents.unused_id("cs") == "cs-2"
        with pytest.raises(AgentExists):
            await agents.create_agent("cs", name="new")
    [gone, saved, *_] = await made.history("agents/cs/memory/late.md")
    assert (gone.message, saved.message) == ("Delete agent cs", "Save files")
    with pytest.raises(ValueError):
        await made.delete_agent("main")


async def test_a_repository_without_a_commit_is_in_no_ones_way(made: Agents) -> None:
    await made.create_agent("cs", name="客服")
    subprocess.run(["git", "init", "-q", str(made.agent_dir("cs") / "new")], check=True)
    await made.delete_agent("cs")
    assert not made.agent_dir("cs").exists()
