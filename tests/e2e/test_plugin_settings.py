"""A saved plugin setting reaches the worker the next session starts with."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from psycopg import sql

from prakta.app import Container, build_container
from prakta.config import Config


@pytest.fixture
async def container(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Container]:
    name = f"prakta_e2e_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(
        "PRAKTA_DATABASE_URL", urlunparse(urlparse(database_url)._replace(path=f"/{name}"))
    )
    for key in ("PRAKTA_DATA_DIR", "PRAKTA_SECRETS_FILE", "PRAKTA_WORK_DIR"):
        monkeypatch.delenv(key, raising=False)
    built = build_container(config=Config.from_env())
    await built.start()
    try:
        yield built
    finally:
        await built.stop()
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (name,),
            )
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


async def test_saved_settings_reach_the_worker(container: Container) -> None:
    await container.plugins.update_settings("claude_code", {"model": "relay-model"})
    [worker] = [w for w in await container.workers.list_workers() if w["name"] == "claude_code"]
    assert worker["models"][0]["id"] == "relay-model"


async def test_disabling_a_channel_plugin_stops_its_channel(container: Container) -> None:
    assert "telegram" in await container.routing.active_channels()
    await container.plugins.disable("telegram")
    assert "telegram" not in await container.routing.active_channels()
    await container.plugins.enable("telegram")
    assert "telegram" in await container.routing.active_channels()


async def test_a_default_model_set_after_start_reaches_the_agents(container: Container) -> None:
    from noeta.testing import ScriptedProvider

    container.models.register_provider_factory("scripted", lambda **_: ScriptedProvider())
    await container.models.create_provider(
        {"name": "Scripted", "kind": "scripted", "models": ["picked-later"]}
    )
    await container.models.set_default_model("picked-later")
    assert container.noeta_host.default_model == "picked-later"
