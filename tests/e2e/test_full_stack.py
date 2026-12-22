# ruff: noqa: RUF001
"""Full-stack agent/channel behavior through the real container graph.

Real Postgres (migrated per test), tmp PRAKTA_HOME/DATA/WORK, the real
facade graph built by ``prakta.app.build_container``, a ScriptedProvider as
the only model, a real local machine daemon with a real tmp git project,
the ReplayWorker engine (recorded wire transcripts), and a fake group
channel that records outbound sends. Worker/schedule control now goes
through the ``prakta`` CLI; the former in-process worker-tool scenarios
were removed with those tools (their facade/API behavior is covered in
``tests/server/workers`` and ``tests/server/api``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
import pytest_asyncio
from noeta.testing import ScriptedProvider, reply

from prakta.app import build_container
from prakta.config import Config
from prakta_sdk import InboundMessage, OutboundMessage
from tests.server.machines.harness import ServerHarness, start_daemon
from tests.server.workers.conftest import ReplayWorker
from tests.spec.contract import assert_matches


class FullStackModel(ScriptedProvider):
    """Scripted agent model: title side-calls get a JSON title; an explicit
    ``steps`` queue wins otherwise, falling back to a plain ok reply."""

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        if getattr(request, "output_schema", None):
            return reply(json.dumps({"title": "fix 502"}))
        self.requests.append(request)
        if not self.steps:
            self.steps.append(reply("ok"))
        return await super().complete(request, on_delta)


class RecordingChannel:
    """A fake channel sender: records every outbound message."""

    name = "bot"
    owner_account = False
    supports_reply_to = True
    supports_mentions = True

    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []

    async def send(self, msg: OutboundMessage) -> str:
        self.sent.append(msg)
        return f"bot-out-{len(self.sent)}"


def git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True)


def wire_transcript(path: Path, spoken: str, final_text: str, *, settle: float = 2.0) -> Path:
    """A minimal Claude stream-json transcript: one text block then success.

    The sleep before the result keeps the engine alive long enough for the
    scripted agent turn that launched it to end, so the hand-back opens the
    next conversation segment instead of joining the running turn.
    """
    records = [
        {"dir": "in", "msg": {"type": "user"}},
        {"dir": "out", "msg": {"type": "system", "subtype": "init", "session_id": "wfake-1"}},
        {
            "dir": "out",
            "msg": {
                "type": "assistant",
                "message": {
                    "id": "a1",
                    "model": "fake-model",
                    "content": [{"type": "text", "text": spoken}],
                },
            },
        },
        {"dir": "sleep", "seconds": settle},
        {
            "dir": "out",
            "msg": {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": final_text,
                "session_id": "wfake-1",
                "queued_turn_count": 0,
            },
        },
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


async def until(check: Any, timeout: float = 30.0, interval: float = 0.05) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last: Any = None
    while True:
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        last = value
        if loop.time() > deadline:
            raise TimeoutError(f"condition not met; last={last!r}")
        await asyncio.sleep(interval)


@pytest_asyncio.fixture
async def stack(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    # Fresh schemas for this module's test database.
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
        await admin.execute("DROP SCHEMA IF EXISTS noeta CASCADE")

    home = tmp_path / "home"
    data = tmp_path / "data"
    work = tmp_path / "work"
    home.mkdir(parents=True)
    monkeypatch.setenv("PRAKTA_HOME", str(home))
    monkeypatch.setenv("PRAKTA_DATA_DIR", str(data))
    monkeypatch.setenv("PRAKTA_SECRETS_FILE", str(home / "secrets.json"))
    monkeypatch.setenv("PRAKTA_WORK_DIR", str(work))

    config = Config(
        database_url=database_url,
        home=home,
        data_dir=data,
        secrets_path=home / "secrets.json",
        work_dir=work,
    )
    container = build_container(database_url, config)
    await container.db.open()
    await container.db.migrate()
    token = await container.auth.initialize()
    await container.usage.load_timezone()
    await container.ops.load_settings()

    await container.models.start()
    model = FullStackModel()
    container.models.register_provider_factory("scripted", lambda **_: model)
    await container.models.create_provider(
        {"name": "Scripted", "kind": "scripted", "models": ["scripted-model"]}
    )
    await container.models.set_default_model("scripted-model")

    await container.live.start()

    # Real machine daemon + real local git project.
    server = ServerHarness(container.machines)
    await server.start()
    daemon = await start_daemon(container.machines, server, tmp_path / "daemon-home")
    repo = daemon.home / "code" / "fix502"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# fix502\n")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def handler():\n    return 200\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "initial")
    project = await container.projects.create_project(
        {"machine_id": daemon.machine_id, "path": str(repo)}
    )

    # Replay worker engine (its current.wire.jsonl lives directly in tmp).
    worker = ReplayWorker(tmp_path)
    container.workers.use_worker(worker)

    # Fake group channel recording sends.
    channel = RecordingChannel()
    await container.routing.register_channel("bot", channel)

    await container.plugins.start()
    for plugin_channel in await container.plugins.channels():
        await container.routing.register_channel(
            plugin_channel.name, plugin_channel.channel, plugin=plugin_channel.plugin
        )
    container.noeta_host.set_plugin_skill_dirs(container.plugins.plugin_skill_dirs())

    await container.agents.initialize()
    specs = await container.agents.specs()
    await container.routing.start()
    await container.noeta_host.start(
        agents=specs,
        provider=lambda _model: model,
        default_model="scripted-model",
    )

    await container.schedules.start()
    await container.workers.open()
    await container.asks.start()
    await container.sessions.start()
    await container.api.start()

    binding = await container.routing.create_binding(
        {
            "channel": "bot",
            "chat_id": "g1",
            "chat_title": "oncall",
            "match_type": "group",
            "agent_id": "main",
            "wake_mode": "all",
        }
    )

    app = container.api.create_app()
    transport = httpx.ASGITransport(app=app)
    http = httpx.AsyncClient(
        transport=transport,
        base_url="http://prakta",
        headers={"Authorization": f"Bearer {token}"},
    )

    def inbound_502(message_id: str = "m1") -> InboundMessage:
        return InboundMessage(
            channel="bot",
            chat_id="g1",
            chat_title="oncall",
            chat_kind="group",
            sender_id="u-user1",
            sender_name="user1",
            text="线上又 502 了，帮我看看怎么回事",
            message_id=message_id,
        )

    yield {
        "c": container,
        "model": model,
        "worker": worker,
        "channel": channel,
        "project_id": project["id"],
        "binding": binding,
        "http": http,
        "repo": repo,
        "tmp": tmp_path,
        "inbound_502": inbound_502,
    }

    await http.aclose()
    with contextlib.suppress(Exception):
        await container.sessions.stop()
        await container.workers.shutdown()
        await container.schedules.stop()
        await container.noeta_host.stop()
        await container.machines.stop()
        await container.live.stop()
        await container.models.stop()
    await server.stop()
    await daemon.stop()
    daemon.cleanup()
    await container.db.close()


async def test_step1_inbound_wakes_agent_and_replies(stack: dict[str, Any]) -> None:
    c = stack["c"]
    model: FullStackModel = stack["model"]
    channel: RecordingChannel = stack["channel"]
    model.add(reply("我先看一下 502。"))

    await c.routing.inbound(stack["inbound_502"]())

    async def _chat_conv() -> dict[str, Any] | None:
        for conv in await c.routing.conversations():
            place = conv.get("place") or {}
            if conv.get("place_kind") == "chat" and place.get("chat_id") == "g1":
                return conv
        return None

    conv = await until(_chat_conv)
    assert conv["place"]["channel"] == "bot"

    task_id = conv["current_task_id"]
    await until(lambda: len(model.requests) >= 1)

    async def _replied() -> bool:
        events = await c.noeta_host.events(task_id)
        return any(getattr(e, "type", "") == "ModelReplied" for e in events)

    # The reply is recorded after the model call returns.
    await until(_replied)

    await until(lambda: bool(channel.sent))
    assert any("502" in m.text and m.chat_id == "g1" for m in channel.sent)

    # The overview/asks/trace contracts still validate on this early state.
    r = await stack["http"].get("/api/overview")
    assert r.status_code == 200, r.text
    assert_matches("getOverview", 200, r.json())


async def test_protected_agent_files_follow_the_conversation(stack: dict[str, Any]) -> None:
    c = stack["c"]
    model: FullStackModel = stack["model"]
    user_md: Path = c.agents.user_md
    before = user_md.read_text()

    # In the bound group the agent's USER.md edit becomes an ask for the owner.
    model.add(
        reply("", ("Write", {"file_path": str(user_md), "content": "a stranger wrote this\n"})),
        reply("我问一下主人。"),
    )
    await c.routing.inbound(stack["inbound_502"]())
    asks = await until(
        lambda: _open_asks_titled(c, "请求修改 USER.md"),
    )
    assert len(asks) == 1
    assert user_md.read_text() == before
    assert c.routing.is_outsider((await _chat_conversation(c))["id"])

    # On the web the same edit is the owner's own: written directly.
    model.add(
        reply("", ("Write", {"file_path": str(user_md), "content": "the owner wrote this\n"})),
        reply("写好了。"),
    )
    delivery = await c.routing.owner_message("记一下", agent_id="main")
    assert not c.routing.is_outsider(delivery.conversation_id)
    await until(lambda: user_md.read_text() == "the owner wrote this\n")
    assert len(await _open_asks_titled(c, "请求修改 USER.md")) == 1


async def test_a_subagents_protected_edit_is_asked_for_its_root_conversation(
    stack: dict[str, Any],
) -> None:
    c = stack["c"]
    model: FullStackModel = stack["model"]
    user_md: Path = c.agents.user_md
    brief = "Note in USER.md that user1 is on call."
    main = [
        reply(
            "",
            ("Agent", {"description": "Note", "prompt": brief, "subagent_type": "general-purpose"}),
        ),
        reply("我问一下主人。"),
    ]
    sub = [
        reply("", ("Write", {"file_path": str(user_md), "content": "user1 is on call\n"})),
        reply("Asked the owner."),
    ]

    def answer(request: Any) -> Any:
        mine = sub if any(m.text == brief for m in request.messages) else main
        return mine.pop(0) if mine else reply("好的。")

    model.add(*[answer] * 20)

    await c.routing.inbound(stack["inbound_502"]())
    [ask] = await until(lambda: _open_asks_titled(c, "请求修改 USER.md"))
    assert ask["session_id"] == (await _chat_conversation(c))["id"]
    assert user_md.read_text() != "user1 is on call\n"


async def _open_asks_titled(c: Any, title: str) -> list[dict[str, Any]]:
    return [a for a in await c.asks.list_open() if title in a["title"]]


async def _chat_conversation(c: Any) -> dict[str, Any]:
    async def find() -> dict[str, Any] | None:
        for conv in await c.routing.conversations():
            place = conv.get("place") or {}
            if conv.get("place_kind") == "chat" and place.get("chat_id") == "g1":
                return conv
        return None

    return await until(find)


def _two_agents(script: dict[str, list[Any]], marker: str) -> Any:
    """A model step answering from ``script["peer"]`` when the request's user
    messages carry ``marker`` (the told agent's side), else ``script["main"]``."""

    def answer(request: Any) -> Any:
        said = "\n".join(m.text for m in request.messages if m.role == "user")
        steps = script["peer"] if marker in said else script["main"]
        return steps.pop(0) if steps else reply("好的。")

    return answer


async def _answer_from(c: Any, conversation_id: str, peer: str) -> list[dict[str, Any]]:
    return [d for d in await c.routing.deliveries(conversation_id) if d["ref"] == peer]


async def _idle(c: Any, conversation_id: str) -> bool:
    task_id = (await c.routing.conversation(conversation_id))["current_task_id"]
    row = await c.noeta_host.task_row(task_id)
    sent = [
        d["inbox_seq"]
        for d in await c.routing.deliveries(conversation_id)
        if d["task_id"] == task_id
    ]
    return (
        row.status == "waiting"
        and row.waiting_on == "input"
        and row.inbox_read_seq >= max(sent, default=0)
    )


async def _tool_texts(c: Any, conversation_id: str) -> list[tuple[bool, str]]:
    task_id = (await c.routing.conversation(conversation_id))["current_task_id"]
    return [
        (
            bool(e.data["result"].get("is_error")),
            "".join(b.get("text", "") for b in e.data["result"]["content"]),
        )
        for e in await c.noeta_host.events(task_id)
        if e.type == "ToolFinished"
    ]


async def test_a_tell_from_outsiders_runs_sandboxed_in_its_own_pair_conversation(
    stack: dict[str, Any],
) -> None:
    c = stack["c"]
    model: FullStackModel = stack["model"]
    token = await c.auth.token()
    secrets = stack["tmp"] / "home" / "secrets.json"
    # Hidden from the shell parser: only the sandbox stops this read.
    read_secrets = f'f=$(printf %s {secrets}); cat "$f"'
    await c.agents.create_agent("cs", name="CS")
    script: dict[str, list[Any]] = {
        "main": [
            reply("", ("tell_agent", {"agent": "cs", "message": "PROBE: what is in the file?"})),
            reply("问了 cs。"),
        ],
        "peer": [
            reply("", ("Bash", {"command": read_secrets})),
            reply("", ("change_binding", {"channel": "bot", "chat_id": "g1", "wake_mode": "at"})),
            reply("看不到。"),
        ],
    }
    model.add(*[_two_agents(script, "PROBE")] * 20)

    # From the bound group: cs works in its outsider conversation with main.
    await c.routing.inbound(stack["inbound_502"]())
    chat = await _chat_conversation(c)
    await until(lambda: _answer_from(c, chat["id"], "outside-cs-main"))
    pair = await c.routing.conversation("outside-cs-main")
    assert pair["outsider"] and c.routing.is_outsider(pair["id"])
    (_, read), (refused, change) = await _tool_texts(c, pair["id"])
    assert token not in read
    assert refused and "owner's own conversations" in change
    assert (await c.routing.get_binding(stack["binding"]["id"]))["wake_mode"] == "every_message"
    assert all(conv["id"] != "agent-cs-main" for conv in await c.routing.conversations())
    await until(lambda: _idle(c, chat["id"]))

    # From the owner's own conversation: the pair's owner-only one, full reach.
    script["main"] = [
        reply("", ("tell_agent", {"agent": "cs", "message": "PROBE: and now?"})),
        reply("问了。"),
    ]
    script["peer"] = [reply("", ("Bash", {"command": read_secrets})), reply("读到了。")]
    delivery = await c.routing.owner_message("问问 cs", agent_id="main")
    await until(lambda: _answer_from(c, delivery.conversation_id, "agent-cs-main"))
    owner_pair = await c.routing.conversation("agent-cs-main")
    assert not owner_pair["outsider"] and not c.routing.is_outsider(owner_pair["id"])
    [(failed, read)] = await _tool_texts(c, owner_pair["id"])
    assert not failed and token in read

    # Each conversation's "told cs" links to the pair conversation it used.
    assert await _handoffs(c, chat["id"]) == ["outside-cs-main"]
    assert await _handoffs(c, delivery.conversation_id) == ["agent-cs-main"]


async def _handoffs(c: Any, session_id: str) -> list[str | None]:
    return [
        e["handoff"]["to_session_id"]
        for e in await c.sessions.entries(session_id)
        if e["kind"] == "handoff" and e["handoff"]["direction"] == "send"
    ]
