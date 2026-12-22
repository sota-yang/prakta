"""The codex worker's app-server client against replayed transcripts."""

from __future__ import annotations

import asyncio
import shlex
import sys
from pathlib import Path
from typing import Any

import pytest

from prakta_plugin_codex import CodexClient, CodexWorker
from prakta_sdk import Asked, Ended, PluginContext, Said, Thought, Tool, Usage
from prakta_sdk.events import WorkerEvent
from prakta_sdk.testing import LocalMachine, transcript


class Secrets:
    async def get(self, key: str) -> str:
        return "sk-test" if key == "OPENAI_API_KEY" else ""

    async def require(self, key: str) -> str:
        return await self.get(key)


def worker(name: str, **settings: Any) -> CodexWorker:
    command = shlex.join([sys.executable, "-m", "prakta_sdk.testing.replay", str(transcript(name))])
    return CodexWorker(
        PluginContext(name="codex", settings={"command": command, **settings}, secrets=Secrets())
    )


@pytest.fixture
def machine(tmp_path: Path) -> LocalMachine:
    return LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"))


async def collect(run: Any, until: type | None = None) -> list[WorkerEvent]:
    events: list[WorkerEvent] = []

    async def drain() -> None:
        async for item in run.stream():
            events.append(item.event)
            if until is not None and isinstance(item.event, until):
                return

    await asyncio.wait_for(drain(), 20)
    return events


async def test_steer_approvals_usage_and_end(machine: LocalMachine, tmp_path: Path) -> None:
    run = await worker("codex-steer").start(
        machine, str(tmp_path), "edit notes", model="gpt-5.6-luna", effort="low", read_only=False
    )
    assert isinstance(run, CodexClient)
    assert run.session_id == "01a283fb-144b-7df2-8e46-1d24ce8c863e"
    await run.say("Also: end your final reply with the word STEERED.")
    events: list[WorkerEvent] = []
    async for item in run.stream():
        events.append(item.event)
        if isinstance(item.event, Asked):
            assert item.event.kind == "permission"
            await run.answer(item.event.ask_id, "allow")
    asked = [e for e in events if isinstance(e, Asked)]
    assert [a.tool_name for a in asked] == ["Bash", "Edit"]
    assert "sed -n" in asked[0].title
    assert asked[1].arg["paths"] == ["/work/repo/notes.txt"]
    tools = [e for e in events if isinstance(e, Tool)]
    assert [(t.phase, t.name) for t in tools] == [
        ("start", "Bash"),
        ("end", "Bash"),
        ("start", "Edit"),
        ("end", "Edit"),
    ]
    assert tools[1].result == "hello world\ncount = 1\n" and not tools[1].is_error
    assert "+count = 2" in tools[3].result
    usages = [e for e in events if isinstance(e, Usage)]
    assert len(usages) == 3
    assert usages[0].cache_read_tokens > 0 and usages[0].model == "gpt-5.6-luna"
    assert [e.text for e in events if isinstance(e, Said) and not e.partial][-1] == "done STEERED"
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure is None
    assert ended.final_text == "done STEERED"

    argv, _cwd, env = machine.spawned[-1]
    assert argv[-3:] == ["app-server", "--enable", "default_mode_request_user_input"]
    assert env["CODEX_HOME"] == f"{tmp_path}/home/.prakta/workers/codex"
    assert env["HOME"] == f"{tmp_path}/home/.prakta/workers/codex/home"
    assert env["TMPDIR"] == f"{tmp_path}/home/.prakta/workers/codex/tmp"
    assert env["OPENAI_API_KEY"] == "sk-test"
    assert "sk-test" not in str(run.state())


async def test_interrupt_closes_the_open_command(machine: LocalMachine, tmp_path: Path) -> None:
    run = await worker("codex-interrupt").start(
        machine, str(tmp_path), "sleep 30", model="", effort="low", read_only=False
    )
    events = await collect(run, until=Asked)
    await run.answer(events[-1].ask_id, "allow")  # type: ignore[union-attr]
    started = await collect(run, until=Tool)
    assert any(isinstance(e, Thought) and not e.partial for e in started)
    await asyncio.wait_for(run.stop(), 20)
    events = await collect(run)
    ends = [e for e in events if isinstance(e, Tool) and e.phase == "end"]
    assert len(ends) == 1 and ends[0].is_error and ends[0].result == "interrupted"
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure == "interrupted"


async def test_request_user_input_is_a_question(machine: LocalMachine, tmp_path: Path) -> None:
    run = await worker("codex-user-input").start(
        machine, str(tmp_path), "ask me", model="", effort="low", read_only=True
    )
    assert run.state()["launch"]["sandbox"] == "read-only"
    events = await collect(run, until=Asked)
    asked = events[-1]
    assert isinstance(asked, Asked) and asked.kind == "question"
    assert asked.questions[0].id == "preferred_color"
    assert [o.label for o in asked.questions[0].options][:2] == ["Red", "Blue"]
    await run.answer(asked.ask_id, "Blue")
    events = await collect(run)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "Blue"


async def test_auth_failure(machine: LocalMachine, tmp_path: Path) -> None:
    run = await worker("codex-error-auth").start(
        machine, str(tmp_path), "Reply ok", model="", effort=None, read_only=False
    )
    events = await collect(run)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure == "auth_expired"
    assert "401" in ended.message


async def test_attach_after_restart(machine: LocalMachine, tmp_path: Path) -> None:
    run = await worker("codex-user-input").start(
        machine, str(tmp_path), "ask me", model="", effort="low", read_only=False
    )
    line = 0
    async for item in run.stream():
        line = item.line
        if isinstance(item.event, Asked):
            asked = item.event
            break
    again = await worker("codex-user-input").attach(machine, "w-1", line, state=run.state())
    await again.answer(asked.ask_id, "Blue")
    events = await collect(again)
    assert not any(isinstance(e, Asked) for e in events)
    assert isinstance(events[-1], Ended) and events[-1].final_text == "Blue"


async def test_codex_home_is_never_under_tmpdir(machine: LocalMachine) -> None:
    env = await worker("codex-steer", home="/tmp/codex").environment(machine)
    assert env["TMPDIR"] == "/tmp/codex/tmp"
    assert not env["CODEX_HOME"].startswith(env["TMPDIR"])


async def test_clean_home_links_git_ssh_and_gh(machine: LocalMachine, tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_ed25519").write_text("key\n")
    (home / ".gitconfig").write_text("[user]\n\tname = Owner\n")
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text("github.com: {}\n")
    clean = home / ".prakta" / "workers" / "codex" / "home"
    (clean / ".config").mkdir(parents=True)
    (clean / ".git-credentials").write_text("its own\n")

    run = await worker("codex-error-auth").start(
        machine, str(tmp_path), "Reply ok", model="", effort=None, read_only=False
    )
    await collect(run)
    assert (clean / ".gitconfig").is_symlink()
    assert (clean / ".gitconfig").read_text() == "[user]\n\tname = Owner\n"
    assert (clean / ".ssh" / "id_ed25519").read_text() == "key\n"
    assert (clean / ".config" / "gh" / "hosts.yml").read_text() == "github.com: {}\n"
    assert not (clean / ".config" / "git").exists()  # the owner has none
    assert not (clean / ".git-credentials").is_symlink()  # a real file stays

    # Started again (or re-attached), the links are simply kept.
    again = await worker("codex-error-auth").start(
        machine, str(tmp_path), "Reply ok", model="", effort=None, read_only=False
    )
    await collect(again)
    assert (clean / ".ssh").resolve() == (home / ".ssh").resolve()


async def test_inherited_codex_variables_are_scrubbed(tmp_path: Path) -> None:
    fake = tmp_path / "fake-codex"
    fake.write_text(f'#!/bin/sh\nenv > "{tmp_path}/env.txt"\necho "codex-cli 0.99.0"\n')
    fake.chmod(0o755)
    machine = LocalMachine(
        tmp_path / "spool",
        home=str(tmp_path / "home"),
        env={
            "PATH": "/usr/bin:/bin",
            "CODEX_THREAD_ID": "outer",
            "CODEX_HOME": "/outer",
            "KEEP": "1",
        },
    )
    engine = CodexWorker(
        PluginContext(name="codex", settings={"command": str(fake)}, secrets=Secrets())
    )
    result = await engine.check(machine)
    assert result.installed and result.version == "0.99.0"
    seen = dict(
        line.split("=", 1)
        for line in (tmp_path / "env.txt").read_text().splitlines()
        if "=" in line
    )
    assert "CODEX_THREAD_ID" not in seen and "PRAKTA_KEEP" not in seen
    assert seen["CODEX_HOME"] == f"{tmp_path}/home/.prakta/workers/codex"
    assert seen["CODEX_API_KEY"] == "sk-test" and seen["KEEP"] == "1"
