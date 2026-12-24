"""Prakta brings a reviewer agent and its weekly schedule once per instance:
created on the first start (or the first start after an upgrade), never
brought back after the owner deleted them."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from psycopg import sql

from prakta.app import build_container
from prakta.config import Config
from prakta.db import Database
from prakta.schedules import REVIEW_SCHEDULE_ID
from prakta.usage import Usage


@pytest.fixture
def config(database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Config]:
    name = f"prakta_e2e_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(
        "PRAKTA_DATABASE_URL", urlunparse(urlparse(database_url)._replace(path=f"/{name}"))
    )
    for key in ("PRAKTA_DATA_DIR", "PRAKTA_SECRETS_FILE", "PRAKTA_WORK_DIR"):
        monkeypatch.delenv(key, raising=False)
    try:
        yield Config.from_env()
    finally:
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (name,),
            )
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


async def started(config: Config) -> tuple[list[str], list[dict[str, object]]]:
    """Start a container, read its agents and schedules, stop it."""
    container = build_container(config=config)
    await container.start()
    try:
        agents = [a.id for a in await container.agents.list_agents()]
        schedules = await container.schedules.list_schedules(agent_id="review")
    finally:
        await container.stop()
    return agents, schedules


async def test_the_reviewer_and_its_schedule_are_seeded_once(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(config.database_url, min_size=1, max_size=1)
    await db.open()
    try:
        await db.migrate()
        await Usage(db).save_timezone("Asia/Tokyo")
    finally:
        await db.close()

    agents, schedules = await started(config)
    assert agents == ["main", "review"]
    soul = (config.data_dir / "agents" / "review" / "SOUL.md").read_text()
    assert "name: 评审" in soul and "prakta-conversations" in soul and "只读的 Worker" in soul
    # So are the skills of Prakta itself, into the shared folder.
    assert (config.data_dir / "skills" / "prakta-bots" / "SKILL.md").exists()
    # Edits grounded in conversations with outsiders go through the owner.
    assert "--include-outsiders" in soul and "ask_owner" in soul
    [weekly] = schedules
    assert weekly["id"] == REVIEW_SCHEDULE_ID
    assert (weekly["cron"], weekly["kind"], weekly["enabled"]) == ("0 10 * * 1", "message", True)
    assert weekly["timezone"] == "Asia/Tokyo"
    assert weekly["session_id"] == "dm-review"
    assert "prakta-conversations" in str(weekly["message"])

    # Instructions nobody changed follow Prakta's; the owner's own stay.
    file = config.data_dir / "agents" / "review" / "SOUL.md"
    former, own = f"{soul}\nFormer.\n", f"{soul}\nMine.\n"
    monkeypatch.setattr(
        "prakta.agents.facade.FORMER_SOULS",
        frozenset({hashlib.sha256(former.encode()).hexdigest()}),
    )
    for was, becomes in ((former, soul), (own, own)):
        file.write_text(was)
        await started(config)
        assert file.read_text() == becomes

    # The owner deletes both; a restart does not bring them back.
    container = build_container(config=config)
    await container.start()
    try:
        await container.schedules.delete(REVIEW_SCHEDULE_ID)
    finally:
        await container.stop()
    shutil.rmtree(config.data_dir / "agents" / "review")
    subprocess.run(
        ["git", "-C", str(config.data_dir), "add", "-A"], check=True, capture_output=True
    )
    agents, schedules = await started(config)
    assert agents == ["main"] and schedules == []
