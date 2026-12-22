from collections.abc import AsyncIterator

import pytest

from prakta.db import Database
from prakta.live import Live
from prakta.machines import Machines
from prakta.projects import Projects
from tests.server.machines.harness import daemon, db, handle, machines, server

__all__ = ["daemon", "db", "handle", "machines", "projects", "server"]


@pytest.fixture
async def projects(db: Database, machines: Machines) -> AsyncIterator[Projects]:
    yield Projects(db, machines, Live(db))
