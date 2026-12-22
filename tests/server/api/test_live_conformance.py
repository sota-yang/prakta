"""The /api/live socket: auth, subscribe snapshots and frame validation."""

from __future__ import annotations

import json

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from tests.spec.contract import build_registry

pytestmark = pytest.mark.asyncio


async def test_live_socket_requires_cookie(world: dict) -> None:
    # The ASGI app is served in-process by httpx; for the real websocket we
    # validate the guard through the mounted middleware on a uvicorn port.
    import asyncio

    import uvicorn

    app = world["container"].api.create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        with pytest.raises((InvalidStatus, ConnectionError, OSError)):
            async with connect(f"ws://127.0.0.1:{port}/api/live"):
                pass
    finally:
        server.should_exit = True
        await task


async def test_live_subscribe_snapshot_frames_validate(world: dict) -> None:
    import asyncio

    import uvicorn

    app = world["container"].api.create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        import httpx

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://prakta"
        ) as http:
            login = await http.post("/api/auth/login", json={"token": world["token"]})
            assert login.status_code == 200, login.text
            cookie = login.headers["set-cookie"].split(";")[0]
        headers = {"Cookie": cookie}
        registry = build_registry()
        import jsonschema

        validator = jsonschema.Draft202012Validator(
            {"$ref": "https://prakta.local/schemas/api.yaml#/components/schemas/LiveServerMessage"},
            registry=registry,
        )
        async with connect(f"ws://127.0.0.1:{port}/api/live", additional_headers=headers) as ws:
            await ws.send(json.dumps({"op": "subscribe", "topics": ["tree", "asks"]}))
            frames = []
            for _ in range(2):
                raw = await asyncio.wait_for(ws.recv(), timeout=10)
                frame = json.loads(raw)
                validator.validate(frame)
                frames.append(frame)
            topics = {f["topic"] for f in frames if f.get("op") == "snapshot"}
            assert {"tree", "asks"} <= topics
            await ws.send(json.dumps({"op": "ping"}))
            pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert pong == {"op": "pong"}
    finally:
        server.should_exit = True
        await task


async def test_session_snapshot_matches_the_contract(world: dict) -> None:
    import jsonschema

    live = world["container"].live
    found, data = await live.snapshot("session:dm-main")
    assert found and data is not None
    jsonschema.Draft202012Validator(
        {"$ref": "https://prakta.local/schemas/api.yaml#/components/schemas/LiveSessionSnapshot"},
        registry=build_registry(),
    ).validate(data)
    assert set(data) == {"session", "items", "next_cursor"}
    found, data = await live.snapshot("session:nope")
    assert found and data is None


async def test_terminal_opens_in_the_branch_worktree_over_the_live_socket(world: dict) -> None:
    import asyncio

    import httpx
    import jsonschema
    import uvicorn

    c = world["container"]
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    )
    branch = await c.projects.create_branch(project["id"], "term-check", base="main")
    run = await c.workers.start(
        "scripted", project_id=project["id"], prompt="look", branch="term-check"
    )
    await c.workers.get_session(run)

    app = c.api.create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    validator = jsonschema.Draft202012Validator(
        {"$ref": "https://prakta.local/schemas/api.yaml#/components/schemas/LiveServerMessage"},
        registry=build_registry(),
    )
    topic = f"terminal:{run}"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://prakta"
        ) as http:
            login = await http.post("/api/auth/login", json={"token": world["token"]})
            cookie = login.headers["set-cookie"].split(";")[0]
        async with connect(
            f"ws://127.0.0.1:{port}/api/live", additional_headers={"Cookie": cookie}
        ) as ws:

            async def next_frame() -> dict:
                frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                validator.validate(frame)
                return frame

            async def read_until(text: str) -> str:
                seen = ""
                while text not in seen:
                    frame = await next_frame()
                    assert frame["topic"] == topic and frame["op"] == "output", frame
                    seen += frame["data"]
                return seen

            await ws.send(json.dumps({"op": "subscribe", "topics": [topic]}))
            assert await next_frame() == {"op": "open", "topic": topic, "cols": 120, "rows": 30}
            await ws.send(json.dumps({"op": "input", "topic": topic, "data": "pwd\n"}))
            assert branch["worktree_path"] in await read_until(branch["worktree_path"])
            await ws.send(json.dumps({"op": "resize", "topic": topic, "cols": 90, "rows": 33}))
            await ws.send(json.dumps({"op": "input", "topic": topic, "data": "stty size\n"}))
            await read_until("33 90")
            await ws.send(json.dumps({"op": "input", "topic": topic, "data": "exit 0\n"}))
            while (frame := await next_frame())["op"] != "exit":
                pass
            assert frame == {"op": "exit", "topic": topic, "code": 0}

            # A conversation has no branch, so no terminal.
            await ws.send(json.dumps({"op": "subscribe", "topics": ["terminal:dm-main"]}))
            frame = await next_frame()
            assert frame["op"] == "exit" and frame["code"] == -1
            assert "does not work on a branch" in frame["reason"]

            # A branch-scoped ref opens the same worktree shell with no session.
            branch_topic = f"terminal:branch:{project['id']}/{branch['name']}"
            await ws.send(json.dumps({"op": "subscribe", "topics": [branch_topic]}))
            assert await next_frame() == {
                "op": "open",
                "topic": branch_topic,
                "cols": 120,
                "rows": 30,
            }

            async def read_branch_until(text: str) -> str:
                seen = ""
                while text not in seen:
                    frame = await next_frame()
                    assert frame["topic"] == branch_topic and frame["op"] == "output", frame
                    seen += frame["data"]
                return seen

            await ws.send(json.dumps({"op": "input", "topic": branch_topic, "data": "pwd\n"}))
            assert branch["worktree_path"] in await read_branch_until(branch["worktree_path"])
            await ws.send(json.dumps({"op": "input", "topic": branch_topic, "data": "exit 0\n"}))
            while (frame := await next_frame())["op"] != "exit":
                pass
            assert frame["topic"] == branch_topic and frame["code"] == 0
    finally:
        server.should_exit = True
        await task
