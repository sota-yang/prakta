"""Transactional publish, LISTEN fan-out, outbox, reconnect and the subscriber API."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import psycopg
import pytest

from prakta.db import Database, notify
from prakta.live import RESYNC, Live, LiveEvent, Subscription


@pytest.fixture
async def live(db: Database) -> AsyncIterator[Live]:
    live = Live(db, reconnect_delay=0.05)
    await live.start()
    yield live
    await live.stop()


async def nothing_arrives(subscription: Subscription, wait: float = 0.3) -> bool:
    try:
        await subscription.get(timeout=wait)
    except TimeoutError:
        return True
    return False


async def test_publish_is_delivered_only_after_commit(live: Live, db: Database) -> None:
    async with live.subscribe(["asks"]) as asks:
        async with db.transaction() as conn:
            await live.publish(conn, "asks", "upsert", {"id": "a1"})
            assert await nothing_arrives(asks)

        assert await asks.get(timeout=5) == LiveEvent("asks", "upsert", {"id": "a1"})


async def test_a_rolled_back_publish_is_never_delivered(live: Live, db: Database) -> None:
    async with live.subscribe(["asks"]) as asks:
        with pytest.raises(RuntimeError):
            async with db.transaction() as conn:
                await live.publish(conn, "asks", "upsert", {"id": "gone"})
                raise RuntimeError("rollback")
        await live.publish_now("asks", "remove", {"id": "a2"})

        assert await asks.get(timeout=5) == LiveEvent("asks", "remove", {"id": "a2"})
        assert await nothing_arrives(asks)


async def test_subscribers_get_only_their_topics(live: Live) -> None:
    one = live.subscribe(["session:a"])
    every_session = live.subscribe(["session:*"])
    tree = live.subscribe(["tree"])
    assert live.subscriber_count() == 3

    await live.publish_now("session:a", "append", {"seq": 1})
    await live.publish_now("session:b", "append", {"seq": 2})
    await live.publish_now("tree", "upsert", {"id": "main"})

    assert (await one.get(timeout=5)).data == {"seq": 1}
    assert await nothing_arrives(one)
    assert [(await every_session.get(timeout=5)).topic for _ in range(2)] == [
        "session:a",
        "session:b",
    ]
    assert await nothing_arrives(every_session, 0.1)
    assert (await tree.get(timeout=5)).topic == "tree"
    assert await nothing_arrives(tree, 0.1)

    one.add(["session:b"])
    one.remove(["session:a"])
    await live.publish_now("session:a", "append", {"seq": 3})
    await live.publish_now("session:b", "append", {"seq": 4})
    assert (await one.get(timeout=5)).data == {"seq": 4}

    for subscription in (one, every_session, tree):
        subscription.close()
    assert live.subscriber_count() == 0


async def test_large_payloads_travel_through_the_outbox(live: Live, db: Database) -> None:
    big = {"text": "x" * 20_000, "id": "e1"}
    async with live.subscribe(["session:big"]) as session:
        async with db.transaction() as conn:
            await live.publish(conn, "session:big", "append", big)
            await live.publish(conn, "session:big", "append", {"id": "e2"})

        assert await session.get(timeout=5) == LiveEvent("session:big", "append", big)
        assert (await session.get(timeout=5)).data == {"id": "e2"}

    async with db.transaction() as conn:
        rows = await (await conn.execute("SELECT topic FROM prakta.live_outbox")).fetchall()
    assert rows == [("session:big",)]


async def test_plain_db_notify_arrives_as_upsert(live: Live, db: Database) -> None:
    async with live.subscribe(["tree"]) as tree:
        async with db.transaction() as conn:
            await notify(conn, "tree", {"id": "main", "status": "running"})
        assert await tree.get(timeout=5) == LiveEvent(
            "tree", "upsert", {"id": "main", "status": "running"}
        )


async def test_publish_rejects_unknown_ops(live: Live) -> None:
    with pytest.raises(ValueError):
        await live.publish_now("tree", "replace", {})


async def test_listen_reconnects_and_tells_subscribers_to_resync(
    live: Live, database_url: str
) -> None:
    async with live.subscribe(["tree"]) as tree:
        pid = live.listener_pid()
        assert pid is not None
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
            await admin.execute("SELECT pg_terminate_backend(%s)", (pid,))

        assert await tree.get(timeout=10) == LiveEvent("*", RESYNC)
        assert live.listener_pid() not in (None, pid)
        await live.publish_now("tree", "upsert", {"after": "reconnect"})
        assert (await tree.get(timeout=5)).data == {"after": "reconnect"}


async def test_fan_out_skips_postgres(db: Database) -> None:
    live = Live(db)
    async with live.subscribe(["thing:*"]) as things:
        live.fan_out("thing:t1", "upsert", {"id": "t1"})
        live.fan_out("tree", "upsert", {})
        assert await things.get(timeout=1) == LiveEvent("thing:t1", "upsert", {"id": "t1"})
        assert await nothing_arrives(things, 0.05)


async def test_a_slow_subscriber_is_told_to_resync_instead_of_blocking(db: Database) -> None:
    live = Live(db)
    async with live.subscribe(["tree"]) as tree:
        for n in range(1001):
            live.fan_out("tree", "upsert", {"n": n})
        assert await tree.get(timeout=1) == LiveEvent("*", RESYNC)
        assert await nothing_arrives(tree, 0.05)


async def test_closing_ends_iteration(db: Database) -> None:
    live = Live(db)
    subscription = live.subscribe(["tree"])

    async def drain() -> list[LiveEvent]:
        return [event async for event in subscription]

    task = asyncio.create_task(drain())
    await asyncio.sleep(0.01)
    subscription.close()
    assert await asyncio.wait_for(task, 1) == []
    assert live.subscriber_count() == 0
