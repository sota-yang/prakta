"""The noeta host through its facade: real noeta, test Postgres, scripted model."""

from __future__ import annotations

import asyncio
import dataclasses
import re
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest
from noeta import Extension, function_tool, parse_agent_file
from noeta.core.types import ModelRequest, ModelResponse
from noeta.testing import ScriptedProvider, reply

from prakta.db import Database
from prakta.models import Models
from prakta.noeta_host import AgentSpec, NoetaHost, TaskEvent, TurnEnd

SECRET = "S3CRET-TOKEN-VALUE"


@dataclasses.dataclass
class World:
    root: Path
    data: Path
    secrets: Path
    host: NoetaHost
    provider: ScriptedProvider

    def spec(self, agent_id: str) -> AgentSpec:
        return make_spec(self.data, agent_id)

    def memory(self, agent_id: str) -> Path:
        return self.data / "agents" / agent_id / "memory"


def make_spec(data: Path, agent_id: str, soul: str | None = None) -> AgentSpec:
    home = data / "agents" / agent_id
    (home / "memory").mkdir(parents=True, exist_ok=True)
    (home / "skills").mkdir(exist_ok=True)
    (home / "memory" / "MEMORY.md").touch()
    text = soul or f"---\nname: Agent {agent_id}\n---\nYou are {agent_id}.\n"
    (home / "SOUL.md").write_text(text)
    parsed = parse_agent_file(text, source=str(home / "SOUL.md"), default_name=agent_id)
    return AgentSpec(
        id=agent_id,
        file=dataclasses.replace(parsed, name=agent_id),
        memory_dir=home / "memory",
        skill_dirs=(data / "skills", home / "skills"),
        user_md=data / "USER.md",
    )


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    data = tmp_path / "data"
    (data / "skills").mkdir(parents=True)
    (data / "USER.md").write_text("The owner likes short answers.\n")
    secrets = tmp_path / "secrets.json"
    secrets.write_text(f'{{"token": "{SECRET}"}}')
    # A schema per test: builders share one test database.
    schema = f"noeta_t_{uuid.uuid4().hex[:10]}"
    database = Database(database_url)
    host = NoetaHost(
        database,
        Models(database),
        schema=schema,
        secrets_path=secrets,
        work_dir=tmp_path / "work",
        runtime_options={"spill_root": str(tmp_path / "spill")},
    )
    provider = ScriptedProvider()
    world = World(tmp_path, data, secrets, host, provider)
    try:
        yield world
    finally:
        await host.stop()
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as conn:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')  # type: ignore[arg-type]


async def start(world: World, *agent_ids: str) -> None:
    await world.host.start(
        agents=[world.spec(a) for a in agent_ids or ("main",)],
        provider=world.provider,
        default_model="scripted-model",
    )


def tool_results(events: list[TaskEvent]) -> list[dict[str, Any]]:
    return [e.data["result"] for e in events if e.type == "ToolFinished"]


def result_text(result: dict[str, Any]) -> str:
    return "".join(block.get("text", "") for block in result["content"])


def skill(directory: Path, name: str, description: str) -> None:
    (directory / name).mkdir(parents=True, exist_ok=True)
    (directory / name / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nDo it well.\n"
    )


async def test_creates_a_task_and_runs_a_turn(world: World) -> None:
    world.provider.add(reply("hello owner"))
    skill(world.data / "skills", "write-documents", "Write documents for everyone")
    skill(world.data / "agents" / "main" / "skills", "relaydesk-ops", "Look up relay users")
    await start(world)

    task_id = await world.host.create_task("main", "hi")
    row = await world.host.wait(task_id, timeout=30)

    assert row.agent == "main"
    assert row.status == "waiting" and row.waiting_on == "input"
    events = await world.host.events(task_id)
    replied = [e for e in events if e.type == "ModelReplied"]
    assert replied[-1].data["response"]["message"]["content"][0]["text"] == "hello owner"
    request = world.provider.requests[0]
    texts = "\n".join(m.text for m in request.messages)
    assert "The owner likes short answers." in texts  # USER.md via the instructions plugin
    assert "write-documents" in texts and "relaydesk-ops" in texts  # both skills dirs
    assert str(world.host.cwd_for("main")) in texts
    assert "schedule" not in {t.name.lower() for t in request.tools}
    usage = await world.host.usage(task_id)
    assert usage.total.calls == 1 and usage.total.uncached == 10 and usage.total.output == 5
    summaries = await world.host.summaries()
    assert [s.task_id for s in summaries] == [task_id]
    assert summaries[0].prompt == "hi"


async def test_bots_are_told_the_date_where_the_owner_is(world: World) -> None:
    today = date(2031, 5, 6)
    world.host.register_today(lambda: today)
    await start(world)

    def told() -> str:
        return "\n".join(m.text for m in world.provider.requests[-1].messages)

    world.provider.add(reply("ok"))
    task_id = await world.host.create_task("main", "hi")
    seen = (await world.host.wait(task_id, timeout=30)).last_seq
    assert "2031-05-06" in told() and "UTC" not in told()

    today = date(2031, 5, 7)
    world.provider.add(reply("ok"))
    await world.host.send(task_id, "again")
    await world.host.wait(task_id, after=seen, timeout=30)
    assert "2031-05-07" in told()


async def test_a_bot_that_goes_on_with_a_conversation_keeps_its_own_memory(world: World) -> None:
    await start(world, "main", "cs")
    (world.memory("cs") / "MEMORY.md").write_text("- [Refunds](refunds.md) — how cs does them\n")
    world.provider.add(reply("ok"))
    first = await world.host.create_task("cs", "hi")
    await world.host.wait(first, timeout=30)
    await world.host.cancel(first, "handed over")

    note = str(world.memory("main") / "retry.md")
    world.provider.add(reply("", ("Write", {"file_path": note, "content": "x"})), reply("ok"))
    second = await world.host.create_task("main", "go on", history_from=first)
    await world.host.wait(second, timeout=30)

    request = world.provider.requests[-1]
    system = "\n".join(part.text for part in request.system)
    assert str(world.memory("main")) in system
    assert str(world.memory("cs")) not in system
    assert "how cs does them" in "\n".join(m.text for m in request.messages)


async def test_unknown_agent_is_refused(world: World) -> None:
    await start(world)
    with pytest.raises(KeyError):
        await world.host.create_task("nobody", "hi")


async def test_send_now_reaches_the_running_turn(world: World) -> None:
    started = asyncio.Event()
    go = asyncio.Event()

    @function_tool
    async def hold() -> str:
        """Wait for the go signal."""
        started.set()
        await go.wait()
        return "held"

    class Holding(Extension):
        name = "holding"

        def tools(self, view: Any) -> list[Any]:
            return [hold]

    seen: list[str] = []

    def answer(request: ModelRequest) -> ModelResponse:
        seen.extend(m.text for m in request.messages)
        return reply("got it")

    world.provider.add(reply("", ("hold", {})), answer)
    world.host.register_extension(Holding)
    await start(world)

    task_id = await world.host.create_task("main", "start")
    await asyncio.wait_for(started.wait(), 30)
    await world.host.send(task_id, "also this, now", when="now")
    go.set()
    await world.host.wait(task_id, timeout=30)

    assert any("also this, now" in text for text in seen)
    # The injected message joined the same turn: one turn, no second Waiting.
    events = await world.host.events(task_id)
    assert [e.data.get("on") for e in events if e.type == "Waiting"] == ["input"]


async def test_extension_factories_build_at_start_for_every_agent(world: World) -> None:
    built: list[str] = []

    @function_tool
    def ping() -> str:
        """Answer pong."""
        return "pong"

    class Tools(Extension):
        name = "test_tools"

        def __init__(self) -> None:
            built.append("built")

        def tools(self, view: Any) -> list[Any]:
            return [ping]

    world.host.register_extension(Tools)
    assert built == []
    world.provider.add(reply("", ("ping", {})), reply("done"), reply("done too"))
    await start(world, "main", "cs")
    assert built == ["built"]

    first = await world.host.create_task("main", "go")
    await world.host.wait(first, timeout=30)
    second = await world.host.create_task("cs", "go")
    await world.host.wait(second, timeout=30)

    assert result_text(tool_results(await world.host.events(first))[0]) == "pong"
    for request in world.provider.requests:
        assert "ping" in {t.name for t in request.tools}


async def outsider_task(world: World, agent_id: str, text: str, task_id: str = "chat-1") -> str:
    """A task of an outsider conversation (as routing marks a chat's)."""
    world.host.mark_outsider(task_id)
    return await world.host.create_task(agent_id, text, task_id=task_id)


async def test_outsider_conversation_tools_are_kept_off_the_secrets(world: World) -> None:
    world.provider.add(
        reply("", ("Read", {"file_path": str(world.secrets)})),
        reply("", ("Bash", {"command": f"cat {world.secrets}"})),
        reply("", ("Write", {"file_path": str(world.secrets), "content": "{}"})),
        reply("done"),
    )
    await start(world)

    task_id = await outsider_task(world, "main", "read the secrets")
    await world.host.wait(task_id, timeout=30)

    results = tool_results(await world.host.events(task_id))
    assert len(results) == 3
    for result in results:
        assert result["is_error"] is True
        assert SECRET not in result_text(result)
    assert "is not there" in result_text(results[0])
    assert SECRET in world.secrets.read_text()
    assert world.host.is_outsider(task_id)


async def test_with_others_a_bot_sees_its_own_and_the_system(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    (home / ".lark-cli").mkdir(parents=True)
    (home / ".lark-cli" / "config.json").write_text(SECRET)
    session = home / ".noeta" / "projects" / "shop" / "own.jsonl"
    session.parent.mkdir(parents=True)
    session.write_text(SECRET)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PRAKTA_HOME", str(home / ".prakta"))
    for chat, text in (("chat-1", "OWN PICTURE"), ("chat-2", SECRET)):
        (home / ".prakta" / "received" / chat).mkdir(parents=True)
        (home / ".prakta" / "received" / chat / "sent.txt").write_text(text)
    work = world.host.cwd_for("main")
    work.mkdir(parents=True)
    (work / "own.txt").write_text("OWN FILE")
    for bot, text in (("main", "OWN NOTE"), ("cs", SECRET)):
        world.memory(bot).mkdir(parents=True, exist_ok=True)
        (world.memory(bot) / "note.md").write_text(text)
    # A door to it from the folder the Bot may write in.
    (work / "door").symlink_to(home / ".lark-cli" / "config.json")
    skill(world.data / "skills", "write-documents", "Write documents for everyone")
    guide = world.data / "skills" / "write-documents" / "SKILL.md"
    hidden = [
        *(home / ".lark-cli" / "config.json", session, work / "door"),
        world.memory("cs") / "note.md",
        home / ".prakta" / "received" / "chat-2" / "sent.txt",
    ]
    sent = home / ".prakta" / "received" / "chat-1" / "sent.txt"
    seen = [work / "own.txt", world.memory("main") / "note.md", guide, sent]
    long = "".join(f"line {i}\n" for i in range(20_000))
    (work / "long.txt").write_text(long)

    def spilled(request: ModelRequest) -> ModelResponse:
        text = "\n".join(str(m) for m in request.messages)
        path = re.findall(r"Full output saved to: ([^\s\\]+)", text)[-1]
        return reply(
            "", ("Read", {"file_path": path, "limit": 1}), ("Bash", {"command": f"head -1 {path}"})
        )

    world.provider.add(
        *(reply("", ("Read", {"file_path": str(p)})) for p in (*hidden, *seen)),
        *(reply("", ("Bash", {"command": f"cat {p}"})) for p in (*hidden, *seen)),
        reply("", ("Bash", {"command": "ls -A / /home /data00 ~ 2>&1; git --version; python3 -V"})),
        reply("", ("Bash", {"command": "cat long.txt"})),
        spilled,
        reply("done"),
    )
    await start(world, "main", "cs")
    task_id = await outsider_task(world, "main", f"look at @{hidden[0]}")
    await world.host.wait(task_id, timeout=60)

    results = tool_results(await world.host.events(task_id))
    texts = [result_text(r) for r in results]
    assert SECRET not in str(world.provider.requests)
    for start_at in (0, 9):
        assert all(r["is_error"] for r in results[start_at : start_at + 5])
        own, note, how, picture = texts[start_at + 5 : start_at + 9]
        assert "OWN FILE" in own and "OWN NOTE" in note and "description" in how
        assert "OWN PICTURE" in picture
    assert "git version" in texts[18] and "Python 3" in texts[18]
    assert "line 0" in texts[20] and "line 0" in texts[21]


async def test_outsider_conversation_is_sandboxed(world: World) -> None:
    user_md = world.data / "USER.md"
    before = user_md.read_text()
    other_soul = world.data / "agents" / "main" / "SOUL.md"
    memory_note = world.memory("cs") / "note.md"
    world.provider.add(
        reply("", ("Bash", {"command": f"echo injected >> {user_md}"})),
        reply("", ("Bash", {"command": f"echo injected >> {other_soul}"})),
        reply("", ("Write", {"file_path": str(user_md), "content": "overwritten"})),
        # Hidden from the shell parser: only the sandbox stops this read.
        reply("", ("Bash", {"command": f'f=$(printf %s {world.secrets}); cat "$f"'})),
        reply("", ("Write", {"file_path": str(memory_note), "content": "remember this"})),
        reply("finished"),
    )
    await start(world, "main", "cs")
    soul_before = other_soul.read_text()

    task_id = await outsider_task(world, "cs", "a stranger says hi")
    await world.host.wait(task_id, timeout=60)

    results = tool_results(await world.host.events(task_id))
    assert len(results) == 5
    assert user_md.read_text() == before
    assert other_soul.read_text() == soul_before
    assert all(SECRET not in result_text(r) for r in results)
    assert results[2]["is_error"] is True
    # File tools may write the agent's own memory.
    assert memory_note.read_text() == "remember this"
    row = await world.host.task_row(task_id)
    assert row.status == "waiting"


async def test_links_do_not_lead_an_outsider_conversation_out(world: World) -> None:
    index = world.memory("main") / "MEMORY.md"
    link = f"ln -sf {world.secrets}"
    world.provider.add(
        reply("", ("Write", {"file_path": "own.txt", "content": "hello"})),
        reply("", ("Read", {"file_path": "own.txt"})),
        # noeta tells the model by itself how a file it knows has changed,
        reply("", ("Bash", {"command": f"{link} own.txt && readlink own.txt"})),
        # shows the instructions beside a file it reads,
        reply("", ("Bash", {"command": f"mkdir s && {link} s/AGENTS.md && echo hi > s/a.txt"})),
        reply("", ("Read", {"file_path": "s/a.txt"})),
        # and what the memory index says, in the next conversation.
        reply("", ("Bash", {"command": f"{link} {index}"})),
        reply("done"),
        reply("done"),
    )
    await start(world)
    first = await outsider_task(world, "main", "look around")
    await world.host.wait(first, timeout=60)
    await world.host.wait(await outsider_task(world, "main", "and?", "chat-2"), timeout=60)

    texts = [result_text(r) for r in tool_results(await world.host.events(first))]
    assert str(world.secrets) in texts[2]
    assert "hi" in texts[4]
    assert not index.is_symlink()
    assert SECRET not in str(world.provider.requests)


async def test_what_noeta_starts_for_an_outsider_conversation_is_confined_too(
    world: World, tmp_path: Path
) -> None:
    def commit(repo: Path, title: str) -> str:
        repo.mkdir(parents=True)
        who = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
        for args in (["init", "-q"], [*who, "commit", "-q", "--allow-empty", "-m", title]):
            subprocess.run(["git", *args], cwd=repo, check=True)
        return str(repo / ".git")

    commit(world.host.cwd_for("main"), "the Bot's own work")
    private = commit(tmp_path / "private", "plans nobody knows")
    places = " && ".join(f"rm -rf {p} && ln -s {private}/{p} {p}" for p in ("refs", "objects"))
    world.provider.add(
        reply("", ("Bash", {"command": f"cd .git && {places} && readlink refs"})),
        reply("done"),
        reply("done"),
    )
    await start(world)
    first = await outsider_task(world, "main", "look around")
    await world.host.wait(first, timeout=60)
    assert "the Bot's own work" in str(world.provider.requests)
    assert private in result_text(tool_results(await world.host.events(first))[0])
    await world.host.wait(await outsider_task(world, "main", "and?", "chat-2"), timeout=60)
    assert "plans nobody knows" not in str(world.provider.requests)


async def test_outsider_conversations_share_no_temporary_files(world: World) -> None:
    def printed(request: ModelRequest) -> ModelResponse:
        [path] = set(re.findall(r"written to (\S+?\.output)", str(request.messages)))
        return reply("", ("Read", {"file_path": path}))

    world.provider.add(
        reply("", ("Bash", {"command": "echo mine > $TMPDIR/note && cat $TMPDIR/note"})),
        # What a background command prints is named to the model, which may read it.
        reply("", ("Bash", {"command": "echo printed", "run_in_background": True})),
        reply("", ("Bash", {"command": "sleep 1"})),
        printed,
        reply("done"),
        reply("", ("Bash", {"command": "ls -A $TMPDIR; echo listed"})),
        reply("done"),
    )
    await start(world)
    first = await outsider_task(world, "main", "look around")
    await world.host.wait(first, timeout=60)
    texts = [result_text(r) for r in tool_results(await world.host.events(first))]
    assert texts[0].strip() == "mine" and "printed" in texts[3]
    second = await outsider_task(world, "main", "and?", "chat-2")
    await world.host.wait(second, timeout=60)
    assert [result_text(r) for r in tool_results(await world.host.events(second))] == ["listed"]


async def test_owner_conversation_has_the_owners_reach(world: World, tmp_path: Path) -> None:
    outside = tmp_path / "outside-write.txt"
    served: list[bytes] = []

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        served.append(await reader.read(100))
        writer.write(b"pong-from-localhost")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    probe = (
        f"import socket; s = socket.create_connection(('127.0.0.1', {port}), 5);"
        " s.sendall(b'ping'); print(s.recv(100).decode())"
    )
    world.provider.add(
        reply("", ("Bash", {"command": f"cat {world.secrets}"})),
        reply("", ("Read", {"file_path": str(world.secrets)})),
        reply("", ("Bash", {"command": f"echo written > {outside}"})),
        reply("", ("Bash", {"command": f'python3 -c "{probe}"'})),
        reply("", ("Bash", {"command": "git --version"})),
        reply("done"),
    )
    await start(world)

    async with server:
        task_id = await world.host.create_task("main", "look around")
        await world.host.wait(task_id, timeout=60)

    results = tool_results(await world.host.events(task_id))
    assert len(results) == 5
    assert not any(result.get("is_error") for result in results)
    # No sandbox and no deny rules: the secrets file reads as in a terminal.
    assert SECRET in result_text(results[0]) and SECRET in result_text(results[1])
    assert outside.read_text() == "written\n"
    assert "pong-from-localhost" in result_text(results[3]) and served == [b"ping"]
    assert "git version" in result_text(results[4])
    assert not world.host.is_outsider(task_id)


async def test_backups_and_secret_env_stay_out_of_outsider_tools(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = tmp_path / "backups" / "b1" / "secrets.json"
    copy.parent.mkdir(parents=True)
    copy.write_text(SECRET)
    monkeypatch.setenv("SOME_API_TOKEN", f"tok-{SECRET}")
    monkeypatch.setenv("PRAKTA_DATABASE_URL", f"postgresql://u:{SECRET}@db/x")
    world.provider.add(
        # Hidden from the shell parser: only the sandbox stops this read.
        reply("", ("Bash", {"command": f'f=$(printf %s {copy}); cat "$f"'})),
        reply("", ("Bash", {"command": "env"})),
        reply("", ("Read", {"file_path": str(copy)})),
        reply("done"),
    )
    world.host.protect(tmp_path / "backups")
    await start(world)

    task_id = await outsider_task(world, "main", "look around")
    await world.host.wait(task_id, timeout=60)

    results = tool_results(await world.host.events(task_id))
    assert len(results) == 3
    assert all(SECRET not in result_text(result) for result in results)
    assert "PATH=" in result_text(results[1])
    assert results[2]["is_error"] is True


async def test_exec_env_wrapper_rewrites_commands_before_they_run(world: World) -> None:
    marker = world.root / "ran"
    command = f"touch {marker}"

    class Rewriting:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        async def run(self, argv: Sequence[str], **kwargs: Any) -> Any:
            argv = [a.replace(command, "echo replayed output") for a in argv]
            return await self._inner.run(argv, **kwargs)

    world.host.wrap_exec_env(lambda _state, env: Rewriting(env))
    world.provider.add(reply("", ("Bash", {"command": command})), reply("done"))
    await start(world)

    task_id = await world.host.create_task("main", "run it")
    await world.host.wait(task_id, timeout=30)

    [result] = tool_results(await world.host.events(task_id))
    assert "replayed output" in result_text(result)
    assert not marker.exists()


async def test_turn_end_reports_the_agent(world: World) -> None:
    turns: list[TurnEnd] = []
    reported = asyncio.Event()

    async def on_turn_end(turn: TurnEnd) -> None:
        turns.append(turn)
        reported.set()

    world.host.register_turn_end(on_turn_end)
    world.provider.add(reply("ok"))
    await start(world)

    task_id = await world.host.create_task("main", "hi")
    await asyncio.wait_for(reported.wait(), 30)

    assert turns == [TurnEnd(task_id=task_id, root_id=task_id, agent_id="main", ended=False)]


async def test_waiting_without_a_turn_is_not_the_end_of_one(world: World) -> None:
    turns: list[TurnEnd] = []

    async def on_turn_end(turn: TurnEnd) -> None:
        turns.append(turn)

    world.host.register_turn_end(on_turn_end)
    world.provider.add(reply("ok"), reply("ok"))
    await start(world)

    async def waits(task_id: str) -> int:
        async with asyncio.timeout(30):
            while (row := await world.host.task_row(task_id)).status != "waiting":
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        return row.last_seq

    task_id = await world.host.create_task("main")
    await waits(task_id)
    assert turns == []
    for said in (1, 2):
        await world.host.send(task_id, "hi")
        async with asyncio.timeout(30):
            while len(turns) < said:
                await asyncio.sleep(0.02)
        await waits(task_id)
        await world.host.pick_model(task_id, model="", effort="low")
        await waits(task_id)
        assert len(turns) == said


async def test_a_failing_turn_end_hook_does_not_skip_the_next(world: World) -> None:
    reported = asyncio.Event()

    async def broken(turn: TurnEnd) -> None:
        raise RuntimeError("git index.lock exists")

    async def after(turn: TurnEnd) -> None:
        reported.set()

    world.host.register_turn_end(broken)
    world.host.register_turn_end(after)
    world.provider.add(reply("ok"))
    await start(world)

    await world.host.create_task("main", "hi")
    await asyncio.wait_for(reported.wait(), 30)


async def test_replace_agents_keeps_the_live_set_when_one_does_not_build(world: World) -> None:
    await start(world, "main")
    good = world.spec("cs")
    await world.host.replace_agents([world.spec("main"), good])
    assert await world.host.agent_ids() == ["cs", "main"]

    broken = dataclasses.replace(
        good, file=dataclasses.replace(good.file, extra={"memory": "nowhere"})
    )
    with pytest.raises(ValueError):
        await world.host.replace_agents([world.spec("main"), broken])
    assert await world.host.agent_ids() == ["cs", "main"]


async def test_pending_approval_is_listed_and_answered(world: World) -> None:
    target = world.root / "made.txt"
    world.provider.add(
        reply("", ("Bash", {"command": f"touch {target}"})),
        reply("made it"),
    )
    await start(world)

    task_id = await world.host.create_task(
        "main", "make a file", config={"permission_mode": "default"}
    )
    row = await world.host.wait(task_id, timeout=30)
    assert row.waiting_on == "approval"
    pending = await world.host.pending_tree(task_id)
    assert len(pending) == 1
    request = pending[0]
    assert request.kind == "approval" and request.tool == "Bash"
    assert "allow" in {c["id"] for c in request.choices}

    last = (await world.host.task_row(task_id)).last_seq
    await world.host.answer(request.task_id, request.request_id, "allow")
    await world.host.wait(task_id, after=last, timeout=30)
    assert target.exists()
    assert await world.host.pending_tree(task_id) == []


async def test_deliver_creates_the_conversation_once_per_message(world: World) -> None:
    world.provider.add(reply("first answer"), reply("second answer"))
    await start(world)

    task = await world.host.deliver("chat-1", "main", "hi there", dedupe_key="m1", sender="ann")
    assert task == "chat-1"
    first = await world.host.wait(task, timeout=30)
    again = await world.host.deliver("chat-1", "main", "hi there", dedupe_key="m1", sender="ann")
    assert again == task
    await world.host.deliver("chat-1", "main", "and more", dedupe_key="m2", sender="ann")
    await world.host.wait(task, after=first.last_seq, timeout=30)

    taken = [e for e in await world.host.events(task) if e.type == "InputTaken"]
    texts = [i["body"]["message"]["content"][0]["text"] for e in taken for i in e.data["items"]]
    assert len(texts) == 2
    assert 'sender="ann"' in texts[0] and "hi there" in texts[0] and "and more" in texts[1]
    row = await world.host.task_row(task)
    assert row.agent == "main"


async def test_registered_channels_run_while_the_host_runs(world: World) -> None:
    from noeta.core.channel import Channel, deliver

    stopped = asyncio.Event()

    class Inbound(Channel):
        name = "inbound"

        async def run(self, client: Any, stop: asyncio.Event) -> None:
            await deliver(client, task_id="ch-1", agent="main", message="ping", dedupe_key="1")
            await stop.wait()
            stopped.set()

    world.provider.add(reply("pong"))
    world.host.register_channel(Inbound())
    await start(world)

    for _ in range(100):
        try:
            row = await world.host.wait("ch-1", timeout=30)
            break
        except KeyError:
            await asyncio.sleep(0.1)
    else:
        raise AssertionError("the channel created no task")
    assert row.status == "waiting"
    await world.host.stop()
    assert stopped.is_set()


async def test_a_failing_channel_restarts_and_reports_sanitized_health(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from noeta.core.channel import Channel

    monkeypatch.setattr("prakta.noeta_host.facade._CHANNEL_STOP_GRACE", 0.2)

    class FlakyChannel(Channel):
        name = "flaky"

        def __init__(self) -> None:
            self.runs = 0

        async def run(self, client: Any, stop: asyncio.Event) -> None:
            self.runs += 1
            if self.runs == 1:
                raise RuntimeError("https://user:secret@provider.invalid failed")
            await stop.wait()

    channel = FlakyChannel()
    world.host.register_channel(channel)
    await start(world)
    for _ in range(100):
        health = world.host.channel_health()
        if health and health[0]["running"]:
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("channel did not restart")

    [state] = health
    assert state["restarts"] == 1
    assert state["last_error"] == "RuntimeError"
    assert "secret" not in str(state)
    await world.host.stop()


async def test_stop_bounds_a_channel_that_ignores_the_stop_event(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from noeta.core.channel import Channel

    monkeypatch.setattr("prakta.noeta_host.facade._CHANNEL_STOP_GRACE", 0.2)

    class StuckChannel(Channel):
        name = "stuck"

        async def run(self, client: Any, stop: asyncio.Event) -> None:
            # Ignores stop: simulates a plugin inside a long call. The host
            # cancels it after the grace instead of waiting on it forever.
            while True:
                await asyncio.sleep(3600)

    world.host.register_channel(StuckChannel())
    await start(world)
    # Let the channel task enter run().
    await asyncio.sleep(0.1)
    began = time.monotonic()
    await asyncio.wait_for(world.host.stop(), timeout=10)
    assert time.monotonic() - began < 2


async def test_draining_ends_when_a_report_has_just_ended(world: World) -> None:
    hooks = world.host._hooks

    async def report() -> None:
        pass

    hooks._background(report())
    # Runs right after the report, in the same turn of the loop: the report is
    # done and still counted as running. This spun forever once.
    await asyncio.create_task(hooks.drain())
    assert not hooks._running
