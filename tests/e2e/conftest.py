"""A whole server on a database of its own, started the way ``prakta serve``
starts it."""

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
