from collections.abc import AsyncIterator

import psycopg
import pytest

from prakta.db import Database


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
