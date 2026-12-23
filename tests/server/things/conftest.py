from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
import pytest

from prakta.db import Database
from prakta.live import Live
from prakta.things import Participant, Things, TimelineEntry

T0 = datetime(2026, 12, 16, 14, 2, tzinfo=timezone(timedelta(hours=8)))

CS = {"kind": "agent", "id": "cs", "name": "relaydesk 客服", "color": "teal"}
MAIN = {"kind": "agent", "id": "main", "name": "主 Bot", "color": "violet"}
CC = {"kind": "worker", "id": "cc", "name": "Claude Code", "icon": "cc"}
CODEX = {"kind": "worker", "id": "codex", "name": "Codex", "icon": "codex"}
USER1 = {"kind": "person", "id": "person:tg:user1", "name": "@user1"}
USER3 = {"kind": "person", "id": "person:tg:user3", "name": "@user3"}
OWNER = {"kind": "owner", "id": "owner", "name": "你"}


@dataclass
class FakeSource:
    """Session facts and timelines as the sessions block would give them."""

    participants: dict[str, Participant] = field(default_factory=dict)
    timelines: dict[str, list[TimelineEntry]] = field(default_factory=dict)

    def add(self, part: Participant) -> None:
        self.participants[part.session_id] = part
        self.timelines.setdefault(part.session_id, [])

    def busy(self, session_id: str, busy: bool) -> None:
        self.participants[session_id] = replace(self.participants[session_id], busy=busy)

    def entry(
        self,
        session_id: str,
        minute: int,
        speaker: dict[str, Any],
        kind: str = "message",
        *,
        cause: str | int | None = None,
        extra: dict[str, Any] | None = None,
        **fields: Any,
    ) -> None:
        line = self.timelines.setdefault(session_id, [])
        seq = len(line) + 1
        at = T0 + timedelta(minutes=minute)
        entry = {
            "id": f"{session_id}#{seq}",
            "seq": seq,
            "at": at.isoformat(),
            "speaker": speaker,
            "kind": kind,
            **fields,
        }
        line.append(
            TimelineEntry(
                entry=entry,
                at=at,
                cause_id=int(cause) if cause is not None else None,
                extra=extra or {},
            )
        )

    async def participant(self, session_id: str, kind: str) -> Participant | None:
        return self.participants.get(session_id)

    async def timeline(self, session_id: str, kind: str) -> Sequence[TimelineEntry]:
        return self.timelines.get(session_id, [])


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    database = Database(database_url, min_size=1, max_size=4)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@pytest.fixture
async def live(db: Database) -> AsyncIterator[Live]:
    live = Live(db, reconnect_delay=0.05)
    await live.start()
    yield live
    await live.stop()


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def things(db: Database, live: Live, source: FakeSource) -> Things:
    things = Things(db, live)
    things.register_source(source)
    return things
