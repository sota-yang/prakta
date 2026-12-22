import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from psycopg import sql

from prakta.app import build_container
from prakta.config import Config
from prakta_demo import runtime
from prakta_demo.replay import MODEL
from prakta_demo.runtime import STEPS
from prakta_demo.world import Seed, load

# The live fixture reuses the server tests' real-daemon harness, which lives
# in the repo's tests package; `pytest demo` doesn't put the repo root on sys.path.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tests.server.machines.harness import DaemonHarness, ServerHarness  # noqa: E402


@pytest.fixture
def scratch_database(database_url: str) -> Iterator[str]:
    """A throwaway database: seed steps write a whole world."""
    name = f"prakta_demo_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    yield urlunparse(urlparse(database_url)._replace(path=f"/{name}"))
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,)
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))


@pytest.fixture
async def seed(
    scratch_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Seed]:
    """A started container on an empty instance plus the demo world, ready for steps."""
    home = tmp_path / "home"
    monkeypatch.setenv("PRAKTA_HOME", str(home))
    monkeypatch.setenv("PRAKTA_DATABASE_URL", scratch_database)
    for name in ("PRAKTA_DATA_DIR", "PRAKTA_SECRETS_FILE", "PRAKTA_WORK_DIR"):
        monkeypatch.delenv(name, raising=False)
    config = Config.from_env()
    world = load()
    container = build_container(config=config)
    MODEL.reset()
    STEPS.clear()
    workers = runtime.prepare(container, hold_ends=True)
    await container.start()
    await runtime.connect(container)
    try:
        yield Seed(
            container=container,
            world=world,
            home=home,
            now=datetime.fromisoformat(world["_meta"]["clock"]["now"]),
            workers=workers,
        )
    finally:
        await container.stop()
        MODEL.bind(None)
        MODEL.reset()


@pytest.fixture
async def live_seed(seed: Seed, tmp_path: Path) -> AsyncIterator[Seed]:
    """``seed`` plus a real daemon joined as the main machine, for steps that
    touch git repos or run workers."""
    machines = seed.container.machines
    server = ServerHarness(machines)
    await server.start()
    local = await machines.ensure_local_join(server.url)
    daemon = DaemonHarness(tmp_path / "daemon-home", server.url)
    code, out = await daemon.cli("join", server.url, local["token"])
    assert code == 0, out
    daemon.machine_id = local["machine_id"]
    await daemon.start()
    await machines.wait_connection(daemon.machine_id, timeout=15)
    try:
        yield seed
    finally:
        await daemon.stop()
        daemon.cleanup()
        await server.stop()
