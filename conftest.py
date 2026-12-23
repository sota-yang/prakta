import os
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql


def _worker_url(base_url: str, worker_id: str) -> str:
    """Derive a worker-private database URL, e.g. .../db -> .../db_gw0."""
    parts = urlsplit(base_url)
    if parts.scheme not in {"postgresql", "postgres"}:
        raise ValueError(
            "PRAKTA_TEST_DATABASE_URL must be a postgresql:// URI; "
            "libpq keyword DSNs are not supported"
        )
    dbname = parts.path.lstrip("/")
    if not dbname:
        raise ValueError("PRAKTA_TEST_DATABASE_URL must name a database")
    worker_db = f"{dbname}_{worker_id}"
    # Postgres identifiers are capped at NAMEDATALEN-1 (63) bytes; overlong
    # names truncate and can collapse two workers onto one database.
    if len(worker_db.encode()) > 63:
        raise ValueError(
            f"worker database name {worker_db!r} exceeds 63 bytes; use a shorter base database name"
        )
    return urlunsplit(parts._replace(path=f"/{worker_db}"))


def _ensure_database(admin_url: str, dbname: str) -> None:
    # autocommit: CREATE DATABASE cannot run inside a transaction block.
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))


def pytest_configure(config: pytest.Config) -> None:
    # Under pytest-xdist each worker needs its own database: fixtures drop and
    # recreate the shared `prakta` schema per test, so workers cannot share one.
    # Rewrite the env var before collection because some modules read it at
    # import time (tests/server/db/test_migrations.py).
    worker_id = os.environ.get("PYTEST_XDIST_WORKER")
    base_url = os.environ.get("PRAKTA_TEST_DATABASE_URL")
    if not worker_id or not base_url:
        return
    try:
        worker_url = _worker_url(base_url, worker_id)
        _ensure_database(base_url, urlsplit(worker_url).path.lstrip("/"))
    except (ValueError, psycopg.Error) as exc:
        pytest.fail(f"cannot set up xdist worker database: {exc}")
    os.environ["PRAKTA_TEST_DATABASE_URL"] = worker_url
    # config.database_url() gives PRAKTA_DATABASE_URL precedence; without this an
    # ambient value would send every worker (and the serve subprocesses) at one
    # shared database, bypassing the per-worker isolation.
    os.environ["PRAKTA_DATABASE_URL"] = worker_url


@pytest.fixture(scope="session")
def database_url() -> str:
    # Fails instead of skipping: a missing database must never let check pass with its tests unrun.
    url = os.environ.get("PRAKTA_TEST_DATABASE_URL")
    if not url:
        pytest.fail(
            "PRAKTA_TEST_DATABASE_URL is unset; "
            "run `export PRAKTA_TEST_DATABASE_URL=$(scripts/test-db.sh)` first"
        )
    try:
        with psycopg.connect(url, connect_timeout=5):
            pass
    except psycopg.Error as exc:
        pytest.fail(f"the test database at PRAKTA_TEST_DATABASE_URL is unreachable: {exc}")
    return url
