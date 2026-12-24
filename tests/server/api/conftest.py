"""Rich real-container fixture for the HTTP contract conformance tests.

Real Postgres (migrated per test), a real machine daemon over its socket,
the real facade graph with a scripted noeta provider and a deterministic
in-memory worker engine, plus one fake plugin directory with views and an action. Every
route is exercised through the ASGI app with an authenticated cookie.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
import pytest_asyncio
import uvicorn
from noeta.testing import ScriptedProvider, reply

import prakta_sdk
from prakta.app import build_container
from prakta.config import Config
from prakta_sdk import CheckResult, ModelInfo, Run, Worker
from prakta_sdk.events import Ended, Said
from tests import scripted_models
from tests.server.machines.harness import free_port


class ScriptedRun(Run):
    """A run whose events are fed through a queue after start; ``answer``
    records choices and can unblock a follow-up."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self.answers: list[tuple[str, str]] = []
        self.session_id = "engine-session-1"
        self.finished = False
        self._closed = False

    def add(self, event: Any) -> None:
        self._queue.put_nowait(event)

    def close(self) -> None:
        self._closed = True
        self._queue.put_nowait(None)

    async def events(self) -> Any:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    async def say(self, text: str) -> None:
        self.add(Said(text=text))

    async def answer(self, ask_id: str, answer: str) -> None:
        self.answers.append((ask_id, answer))

    async def stop(self) -> None:
        self.add(Ended(final_text="", failure="interrupted"))
        self.close()
        self.finished = True


class ScriptedWorker(Worker):
    name = "scripted"

    def __init__(self) -> None:
        super().__init__()
        self.runs: list[ScriptedRun] = []
        self.checks = 0

    def models(self) -> tuple[ModelInfo, ...]:
        return (ModelInfo(id="scripted-model", effort=("low", "medium", "high"), default=True),)

    async def check(self, machine: Any) -> CheckResult:
        self.checks += 1
        return CheckResult(
            installed=True,
            version="9.9.9",
            logged_in=True,
            detail="scripted ok",
            models=self.models(),
        )

    async def found(self, machine: Any) -> list[Any]:
        return []

    async def start(
        self,
        machine: Any,
        where: str,
        prompt: str,
        *,
        model: str,
        effort: str | None,
        read_only: bool,
        resume: str | None = None,
    ) -> Run:
        run = ScriptedRun()
        self.runs.append(run)
        return run

    async def attach(
        self, machine: Any, run_id: str, after_line: int = 0, *, state: Any = None
    ) -> Run:
        return self.runs[0] if self.runs else ScriptedRun()


DEMO_PLUGIN = """
import asyncio

import prakta_sdk


async def summary(ctx, target):
    return prakta_sdk.Rows(rows=(
        prakta_sdk.Row(text="first", aside="12", href="session:w-demo"),
        prakta_sdk.Row(text="second", actions=(prakta_sdk.Button("greet", {"who": "ada"}),)),
    ))


async def branch(ctx, target):
    return prakta_sdk.Markdown(text="on " + target.branch)


async def greet(ctx, input):
    return prakta_sdk.ActionResult(
        text=ctx.settings["greeting"] + " " + input["who"],
        shape=prakta_sdk.Facts(items=(prakta_sdk.Fact("who", input["who"]),)),
    )


async def card_check(ctx):
    return prakta_sdk.Check(True, "", "ada", incomplete=True)


async def card_sign_in(ctx, show):
    show("https://example.com/card", text="confirm the card")
    await asyncio.sleep(60)
"""


def write_fake_plugin(root: Path, tag: str) -> None:
    module = f"demo_card_mod_{tag}"
    plugin = root / "demo_card"
    (plugin / ".noeta-plugin").mkdir(parents=True)
    (plugin / ".noeta-plugin" / "plugin.json").write_text(
        json.dumps(
            {
                "name": "demo_card",
                "version": "0.1.0",
                "title": "Demo Card Plugin",
                "description": "Conformance fake plugin",
                "api": prakta_sdk.API,
                "views": [
                    {
                        "name": "summary",
                        "title": "Demo view",
                        "places": ["home", "page"],
                        "run": f"{module}:summary",
                    },
                    {
                        "name": "demo_panel",
                        "title": "Demo panel",
                        "places": ["side"],
                        "needs": "branch",
                        "run": f"{module}:branch",
                    },
                ],
                "actions": [
                    {
                        "name": "greet",
                        "title": "Greet",
                        "input": [
                            {"key": "who", "title": "Who", "type": "string", "required": True}
                        ],
                        "ask": True,
                        "run": f"{module}:greet",
                    }
                ],
                "events": [{"name": "greeted", "title": "Someone was greeted"}],
                "accounts": [
                    {
                        "name": "card",
                        "title": "Card",
                        "check": f"{module}:card_check",
                        "sign_in": f"{module}:card_sign_in",
                    }
                ],
                "settings": [
                    {"key": "greeting", "title": "Greeting", "type": "string", "default": "hi"}
                ],
            }
        )
    )
    (plugin / f"{module}.py").write_text(DEMO_PLUGIN.replace("demo_card_mod", module))
    skill = plugin / "skills" / "demo-guide"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: demo-guide\ndescription: fake plugin skill\n---\n# Demo\n"
    )


def git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    done = subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout


@contextlib.asynccontextmanager
async def served(container: Any) -> AsyncIterator[str]:
    """The app on a port of its own, for what must come over the network."""
    port = free_port()
    app = container.api.create_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await serving


class Sender:
    """A channel that takes everything."""

    async def send(self, msg: Any) -> str:
        return "out-1"


@pytest_asyncio.fixture
async def world(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    # Fresh schema for this test module.
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.execute("DROP SCHEMA IF EXISTS noeta CASCADE")

    config = Config(
        database_url=database_url,
        home=tmp_path / "home",
        data_dir=tmp_path / "data",
        secrets_path=tmp_path / "home" / "secrets.json",
        work_dir=tmp_path / "work",
    )
    config.home.mkdir(parents=True, exist_ok=True)
    # Facades the composition root constructs without explicit paths resolve
    # them from the environment; isolate them per test.
    monkeypatch.setenv("PRAKTA_HOME", str(config.home))
    monkeypatch.setenv("PRAKTA_DATA_DIR", str(config.data_dir))
    monkeypatch.setenv("PRAKTA_SECRETS_FILE", str(config.secrets_path))
    monkeypatch.setenv("PRAKTA_WORK_DIR", str(config.work_dir))
    write_fake_plugin(config.data_dir / "plugins", uuid.uuid4().hex[:10])

    container = build_container(database_url, config)
    await container.db.open()
    await container.db.migrate()
    token = await container.auth.initialize()
    await container.agents.initialize()
    await container.models.start()

    # Scripted model provider for any real noeta turn.
    scripted = ScriptedProvider([reply("ok")])
    await scripted_models.connect(container.models, scripted, "scripted-model")

    # Replace the discovered worker engines with one deterministic fake.
    fake_worker = ScriptedWorker()
    container.workers.use_worker(fake_worker)

    # Real daemon joined to a local uvicorn hub (the same path as production).
    from tests.server.machines.harness import ServerHarness, start_daemon

    server = ServerHarness(container.machines)
    await server.start()
    # Plain sh as the login shell: terminal tests read what it prints.
    daemon = await start_daemon(
        container.machines, server, tmp_path / "daemon-home", extra_env={"SHELL": "/bin/sh"}
    )

    # Real local git repository for project/branch/file routes.
    repo = tmp_path / "daemon-home" / "code" / "demo-repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# demo\n")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("print('hi')\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "initial")

    await container.live.start()
    await container.plugins.sync_installs()
    async with container.db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.plugin_installs SET enabled = true WHERE name = 'demo_card'"
        )
    await container.plugins.start()
    await container.schedules.start()
    await container.workers.open()
    await container.asks.start()
    await container.sessions.start()

    # Start noeta with the scripted provider (the production startup wiring
    # is being filled by the app builder; tests drive the same seam).
    from tests.server.session_world import make_spec

    specs = [make_spec(config.data_dir, info.id) for info in await container.agents.list_agents()]
    await container.noeta_host.start(
        agents=specs,
        provider=lambda _model: scripted,
        default_model="scripted-model",
    )
    container.noeta_host.register_extension(container.routing.agent_tools_extension)
    container.noeta_host.register_turn_end(container.agents.on_turn_end)
    await container.api.start()

    app = container.api.create_app()
    container.commands.serve(app, container.auth.token)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://prakta") as http:
        login = await http.post("/api/auth/login", json={"token": token})
        assert login.status_code == 200, login.text
        yield {
            "http": http,
            "container": container,
            "config": config,
            "tmp": tmp_path,
            "daemon": daemon,
            "server": server,
            "repo": repo,
            "worker": fake_worker,
            "token": token,
            "model": scripted,
        }

    await container.sessions.stop()
    await container.workers.shutdown()
    await container.schedules.stop()
    await container.noeta_host.stop()
    await container.live.stop()
    await container.models.stop()
    await server.stop()
    await daemon.stop()
    await container.db.close()
