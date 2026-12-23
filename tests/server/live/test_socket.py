"""The /api/live WebSocket over a real uvicorn server, behind the auth guard."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from prakta.auth import Auth
from prakta.db import Database
from prakta.live import Live


class FakeTerminals:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    async def attach(
        self, terminal_id: str, send: Callable[[dict[str, Any]], Awaitable[None]]
    ) -> Callable[[], Awaitable[None]]:
        self.calls.append(("attach", terminal_id))
        topic = f"terminal:{terminal_id}"
        await send({"op": "open", "topic": topic, "cols": 80, "rows": 24})
        await send({"op": "output", "topic": topic, "data": "$ "})

        async def detach() -> None:
            self.calls.append(("detach", terminal_id))

        return detach

    async def input(self, terminal_id: str, data: str) -> None:
        self.calls.append(("input", terminal_id, data))

    async def resize(self, terminal_id: str, cols: int, rows: int) -> None:
        self.calls.append(("resize", terminal_id, cols, rows))


@pytest.fixture
async def stack(db: Database, tmp_path: Path) -> AsyncIterator[tuple[str, Auth, Live]]:
    auth = Auth(db, secrets_path=tmp_path / "secrets.json")
    await auth.initialize()
    live = Live(db, reconnect_delay=0.05)

    async def tree(_topic: str) -> dict[str, Any]:
        return {"agents": ["main"]}

    live.register_snapshot("tree", tree)
    await live.start()
    app = Starlette(
        routes=[*auth.routes(), WebSocketRoute("/api/live", live.websocket)],
        middleware=[auth.middleware()],
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"127.0.0.1:{port}", auth, live
    finally:
        server.should_exit = True
        await task
        await live.stop()


async def login(address: str, auth: Auth) -> str:
    async with httpx.AsyncClient(base_url=f"http://{address}") as http:
        response = await http.post("/api/auth/login", json={"token": await auth.token()})
    return response.cookies["prakta_session"]


@asynccontextmanager
async def socket(address: str, cookie: str) -> AsyncIterator[ClientConnection]:
    headers = {"Cookie": f"prakta_session={cookie}"}
    async with connect(f"ws://{address}/api/live", additional_headers=headers) as ws:
        yield ws


async def frame(ws: ClientConnection, timeout: float = 5) -> dict[str, Any]:
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


async def silent(ws: ClientConnection, wait: float = 0.3) -> bool:
    try:
        await asyncio.wait_for(ws.recv(), wait)
    except TimeoutError:
        return True
    return False


async def send(ws: ClientConnection, message: dict[str, Any]) -> None:
    await ws.send(json.dumps(message))


async def test_live_socket_without_a_cookie_is_rejected(stack: tuple[str, Auth, Live]) -> None:
    address, auth, _live = stack
    with pytest.raises(InvalidStatus) as missing:
        async with connect(f"ws://{address}/api/live"):
            pass
    assert missing.value.response.status_code == 401

    bearer = {"Authorization": f"Bearer {await auth.token()}"}
    with pytest.raises(InvalidStatus):
        async with connect(f"ws://{address}/api/live", additional_headers=bearer):
            pass
    with pytest.raises(InvalidStatus):
        async with socket(address, "forged"):
            pass


async def test_subscribe_snapshot_frames_ping_and_unsubscribe(
    stack: tuple[str, Auth, Live],
) -> None:
    address, auth, live = stack
    async with socket(address, await login(address, auth)) as ws:
        await send(ws, {"op": "subscribe", "topics": ["tree", "session:w502", "*"]})
        assert await frame(ws) == {"topic": "tree", "op": "snapshot", "data": {"agents": ["main"]}}
        # A topic without a snapshot is answered too: read it again.
        assert await frame(ws) == {"topic": "session:w502", "op": "snapshot", "data": None}

        await live.publish_now("session:w502", "append", {"seq": 7})
        await live.publish_now("session:other", "append", {"seq": 1})
        assert await frame(ws) == {"topic": "session:w502", "op": "append", "data": {"seq": 7}}
        assert await silent(ws)

        await send(ws, {"op": "ping"})
        assert await frame(ws) == {"op": "pong"}

        await send(ws, {"op": "unsubscribe", "topics": ["session:w502"]})
        await send(ws, {"op": "ping"})
        assert await frame(ws) == {"op": "pong"}
        await live.publish_now("session:w502", "append", {"seq": 8})
        await live.publish_now("tree", "upsert", {"id": "main"})
        assert await frame(ws) == {"topic": "tree", "op": "upsert", "data": {"id": "main"}}

        await ws.send("not json")
        await send(ws, {"op": "ping"})
        assert await frame(ws) == {"op": "pong"}
    for _ in range(100):
        if live.subscriber_count() == 0:
            break
        await asyncio.sleep(0.01)
    assert live.subscriber_count() == 0


async def test_terminal_frames_go_to_the_registered_handler(
    stack: tuple[str, Auth, Live],
) -> None:
    address, auth, live = stack
    terminals = FakeTerminals()
    live.register_terminal_handler(terminals)
    async with socket(address, await login(address, auth)) as ws:
        await send(ws, {"op": "subscribe", "topics": ["terminal:w502"]})
        assert await frame(ws) == {"op": "open", "topic": "terminal:w502", "cols": 80, "rows": 24}
        assert await frame(ws) == {"op": "output", "topic": "terminal:w502", "data": "$ "}

        await send(ws, {"op": "input", "topic": "terminal:w502", "data": "make check\n"})
        await send(ws, {"op": "resize", "topic": "terminal:w502", "cols": 120, "rows": 30})
        await send(ws, {"op": "input", "topic": "terminal:not-attached", "data": "x"})
        await send(ws, {"op": "unsubscribe", "topics": ["terminal:w502"]})
        await send(ws, {"op": "ping"})
        assert await frame(ws) == {"op": "pong"}

    assert terminals.calls == [
        ("attach", "w502"),
        ("input", "w502", "make check\n"),
        ("resize", "w502", 120, 30),
        ("detach", "w502"),
    ]


async def test_a_listen_reconnect_resends_snapshots(
    stack: tuple[str, Auth, Live], database_url: str
) -> None:
    address, auth, live = stack
    async with socket(address, await login(address, auth)) as ws:
        await send(ws, {"op": "subscribe", "topics": ["tree", "asks"]})
        assert [(await frame(ws))["op"] for _ in range(2)] == ["snapshot", "snapshot"]

        pid = live.listener_pid()
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
            await admin.execute("SELECT pg_terminate_backend(%s)", (pid,))

        resent = [await frame(ws, timeout=10), await frame(ws)]
        assert sorted(resent, key=lambda f: f["topic"]) == [
            {"topic": "asks", "op": "snapshot", "data": None},
            {"topic": "tree", "op": "snapshot", "data": {"agents": ["main"]}},
        ]


async def test_stopping_live_closes_its_sockets(stack: tuple[str, Auth, Live]) -> None:
    address, auth, live = stack
    async with socket(address, await login(address, auth)) as ws:
        await send(ws, {"op": "subscribe", "topics": ["tree"]})
        assert (await frame(ws))["op"] == "snapshot"
        await live.stop()
        with pytest.raises(ConnectionClosed) as closed:
            await frame(ws)
    assert closed.value.rcvd is not None
    assert closed.value.rcvd.code == 1012
