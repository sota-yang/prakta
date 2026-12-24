"""``prakta-demo serve [--reset]``: a Prakta instance holding the demo world;
``prakta-demo record`` keeps what it answers for the shell's tests."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import shutil
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import uvicorn
from starlette.applications import Starlette

from prakta.app import Container, build_container
from prakta.config import Config
from prakta.server_cli import WS_MAX_SIZE, owner_auth
from prakta_demo import agents, chats, clock, extras, projects, runtime, setup, tasks, work
from prakta_demo.record import record
from prakta_demo.world import Seed, load

#: extras before chats: the replayed schedules wake their conversations.
log = logging.getLogger("prakta_demo")

STEPS = (setup, agents, projects, extras, chats, work, tasks, clock)


async def drop_everything(config: Config) -> None:
    """Empty the instance: both schemas and the data dir (only under PRAKTA_HOME)."""
    async with await psycopg.AsyncConnection.connect(config.database_url, autocommit=True) as conn:
        await conn.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await conn.execute("DROP SCHEMA IF EXISTS noeta CASCADE")
    if config.data_dir.is_relative_to(config.home) and config.data_dir.exists():
        shutil.rmtree(config.data_dir)


async def seed_world(
    container: Container, config: Config, world: dict[str, Any], workers: Any
) -> None:
    state = Seed(
        container=container,
        world=world,
        home=config.home,
        # The world's day is today: usage and "done today" read the clock.
        now=datetime.now(UTC),
        workers=workers,
    )
    for step in STEPS:
        await step.seed(state)
    await _write_id_map(container, world, state, config.home / "demo-ids.json")


#: World plugin ids used by the visual script -> real plugin names.
_ID_PLUGINS = {
    "tg": "telegram",
    "tg-own": "telegram_own",
    "fs": "feishu",
    "fs-own": "feishu_own",
    "noeta": "noeta_worker",
    "cc": "claude_code",
    "codex": "codex",
    "gh": "github_prs",
    "news": "news",
}
_ID_WORKERS = {"cc": "claude_code", "codex": "codex", "noeta": "noeta_worker"}


async def _write_id_map(
    container: Container, world: dict[str, Any], state: Seed, path: Path
) -> None:
    """World id -> real id for the visual comparison script.

    The seed steps register most ids; worker sessions spawned from chat
    turns and plugin ids are resolved here. ``dm-<agent>`` is kept as the
    canonical id the session view resolves lazily, so no empty DM is created
    at seed time (it would inflate today's conversation count).
    """
    for agent in world.get("agents", []):
        agent_id = str(agent.get("id") or "")
        if agent_id:
            state.ids.setdefault(f"dm-{agent_id}", f"dm-{agent_id}")
    sessions = await container.workers.list_sessions()
    for ws in sessions:
        for world_session in world.get("worker_sessions", []):
            world_id = str(world_session["id"])
            if world_id in state.ids:
                continue
            if str(ws.get("branch")) != str(world_session.get("branch")):
                continue
            if str(ws.get("worker")) != _ID_WORKERS.get(str(world_session.get("worker")), ""):
                continue
            state.ids[world_id] = str(ws["id"])
    for world_id, real in _ID_PLUGINS.items():
        state.ids.setdefault(world_id, real)
    path.write_text(json.dumps(state.ids, indent=1, ensure_ascii=False))


async def _main_machine(container: Container) -> dict[str, Any] | None:
    return next((m for m in await container.machines.list_machines() if m.get("is_main")), None)


async def _seed_when_connected(container: Container, config: Config, workers: Any) -> None:
    """Seed once the main machine's daemon is connected (projects and
    workers need it), then mark the instance seeded."""
    marker = config.home / "demo-seeded"
    if marker.exists():
        return
    try:
        # The main machine appears when the daemon's join token is minted.
        while not (main := await _main_machine(container)):
            await asyncio.sleep(0.5)
        await container.machines.wait_connection(str(main["id"]), timeout=None)
        await seed_world(container, config, load(), workers)
    except Exception:
        log.exception("prakta-demo: seeding failed")
        return
    marker.write_text("seeded\n")
    print("prakta-demo: the demo world is seeded", flush=True)


def serve(host: str, port: int, *, reset: bool) -> None:
    """``prakta serve`` for the demo: the same app with the replay model, the
    replaying workers and recording channel senders. An unseeded instance
    seeds itself once this machine's daemon connects."""
    config = Config.from_env()
    if reset:
        asyncio.run(drop_everything(config))
        (config.home / "demo-seeded").unlink(missing_ok=True)
    container = build_container(config=config)
    workers = runtime.prepare(container, hold_ends=True)
    tasks: set[asyncio.Task[None]] = set()

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        await container.start()
        await runtime.connect(container)
        task = asyncio.create_task(_seed_when_connected(container, config, workers))
        tasks.add(task)
        try:
            yield
        finally:
            task.cancel()
            await container.stop()

    app = container.api.create_app(lifespan=lifespan)
    app.state.container = container
    container.commands.serve(app, container.auth.token)
    token = asyncio.run(owner_auth(config).token())
    print(f"Prakta demo on http://{host}:{port}  owner token: {token}", flush=True)
    uvicorn.run(app, host=host, port=port, ws_max_size=WS_MAX_SIZE)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="prakta-demo")
    commands = parser.add_subparsers(dest="command", required=True)
    served = commands.add_parser(
        "serve", help="serve the demo; an empty instance seeds itself once its daemon joins"
    )
    served.add_argument("--host", default="127.0.0.1")
    served.add_argument("--port", type=int, default=7821)
    served.add_argument("--reset", action="store_true", help="drop Prakta's data first")
    recorded = commands.add_parser(
        "record", help="write what a served demo answers to the shell's mock data"
    )
    recorded.add_argument("--server", default="http://127.0.0.1:7821")
    recorded.add_argument("--home", type=Path, required=True, help="its PRAKTA_HOME")
    args = parser.parse_args(argv)
    if args.command == "serve":
        serve(args.host, args.port, reset=args.reset)
    else:
        record(args.server, args.home)
