import os

import psycopg
import pytest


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
