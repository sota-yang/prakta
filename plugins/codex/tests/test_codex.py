"""The codex worker's app-server client against replayed transcripts."""

from __future__ import annotations

import asyncio
import json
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


async def environment(engine: CodexWorker, machine: LocalMachine) -> dict[str, str]:
    return await engine.environment(machine, await engine.own_home(machine))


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
    env = await environment(worker("codex-steer", home="/tmp/codex"), machine)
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

    def handed_down() -> dict[str, str]:
        lines = (tmp_path / "env.txt").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    result = await engine.check(machine)
    assert result.installed and result.version == "0.99.0"
    seen = handed_down()
    assert "CODEX_THREAD_ID" not in seen and "PRAKTA_KEEP" not in seen
    assert seen["CODEX_HOME"] == f"{tmp_path}/home/.prakta/workers/codex"
    assert seen["CODEX_API_KEY"] == "sk-test" and seen["KEEP"] == "1"

    # Without a login of Prakta's the daemon's own CODEX_HOME stands.
    unkeyed = CodexWorker(PluginContext(name="codex", settings={"command": str(fake)}))
    await unkeyed.check(machine)
    seen = handed_down()
    assert seen["CODEX_HOME"] == "/outer" and "CODEX_THREAD_ID" not in seen


class AuthFile:
    async def get(self, key: str) -> str:
        return '{"tokens": "stored"}' if key == "CODEX_AUTH_JSON" else ""

    async def require(self, key: str) -> str:
        return await self.get(key)


async def test_which_home_codex_runs_in(machine: LocalMachine, tmp_path: Path) -> None:
    own = f"{tmp_path}/home/.prakta/workers/codex"
    assert await environment(CodexWorker(), machine) == {"PRAKTA_KEEP": "CODEX_HOME"}
    stored = CodexWorker(PluginContext(name="codex", secrets=AuthFile()))
    assert (await environment(stored, machine))["CODEX_HOME"] == own
    named = CodexWorker(PluginContext(name="codex", settings={"home": "~/mine"}))
    assert (await environment(named, machine))["CODEX_HOME"] == f"{tmp_path}/home/mine"


async def test_the_owners_login_is_never_written_over(
    machine: LocalMachine, tmp_path: Path
) -> None:
    login = tmp_path / "home" / ".codex" / "auth.json"
    login.parent.mkdir(parents=True)
    login.write_text("mine")
    for home in ("~/.codex", f"{tmp_path}/home/.codex/"):
        engine = listing(tmp_path, home=home)
        engine.context = PluginContext(
            name="codex", settings=engine.context.settings, secrets=AuthFile()
        )
        await engine.check(machine)
        await engine.prepare_home(machine, await engine.own_home(machine))
        # One from before runs kept their home.
        await engine.attach(machine, "w-1", state={"idle": True, "launch": {}})
    assert login.read_text() == "mine"
    assert [p.name for p in login.parent.iterdir()] == ["auth.json"]


async def test_a_run_stays_in_the_home_it_began_in(machine: LocalMachine, tmp_path: Path) -> None:
    async def goes_on(engine: CodexWorker, launch: dict[str, Any]) -> dict[str, Any]:
        run = await engine.attach(machine, "w-1", state={"idle": True, "launch": launch})
        return dict(json.loads(json.dumps(run.state()))["launch"])

    spec = await CodexWorker().spec(machine, str(tmp_path), model="", effort=None, read_only=False)
    begun = await goes_on(CodexWorker(), {"cwd": str(tmp_path), "home": spec.home})
    assert begun["home"] == ""
    # A key was filled in since: new runs go elsewhere, this one does not.
    keyed = CodexWorker(PluginContext(name="codex", secrets=AuthFile()))
    assert await goes_on(keyed, begun) == begun
    # What was running before that was kept ran in Prakta's own.
    del begun["home"]
    own = f"{tmp_path}/home/.prakta/workers/codex"
    assert (await goes_on(CodexWorker(), begun))["home"] == own


LISTING_CODEX = """
import json, sys
def option(name):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith(name + "=")), None)
if "--version" in sys.argv:
    print("codex-cli 0.167.2")
elif "login" in sys.argv:
    print("Not logged in", file=sys.stderr)
    sys.exit(0 if "--signed-in" in sys.argv else 1)
else:
    results = {
        "config/read": {"config": {
            "model": option("--uses"), "model_reasoning_effort": option("--uses") and "ultra"}},
        "account/read": {
            "account": {"type": "chatgpt", "email": option("--account")}
            if option("--account") else None,
            "requiresOpenaiAuth": "--own-provider" not in sys.argv,
        },
    }
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("method") == "initialize":
            print(json.dumps({"id": message["id"], "result": {}}), flush=True)
        if message.get("method") in results:
            reply = {"id": message["id"], "result": results[message["method"]]}
            print(json.dumps(reply), flush=True)
        if message.get("method") == "model/list":
            print(json.dumps({"id": message["id"], "result": {"data": [
                {"id": "gpt-6.1-sol", "displayName": "GPT-6.1-Sol", "isDefault": True,
                 "description": "Strongest", "defaultReasoningEffort": "medium",
                 "supportedReasoningEfforts": [
                     {"reasoningEffort": "ultra"}, {"reasoningEffort": "low"}]},
                {"id": "gpt-5.5", "displayName": "GPT-5.5", "supportedReasoningEfforts": []},
            ]}}), flush=True)
"""


def listing(tmp_path: Path, *flags: str, key: bool = True, **settings: Any) -> CodexWorker:
    path = tmp_path / "codex.py"
    path.write_text(LISTING_CODEX)
    command = shlex.join([sys.executable, str(path), *flags])
    return CodexWorker(
        PluginContext(
            name="codex",
            settings={"command": command, **settings},
            secrets=Secrets() if key else None,
        )
    )


async def test_check_lists_the_models_codex_offers(machine: LocalMachine, tmp_path: Path) -> None:
    sol, older = (await listing(tmp_path).check(machine)).models
    assert (sol.id, sol.name, sol.description) == ("gpt-6.1-sol", "GPT-6.1-Sol", "Strongest")
    assert (sol.default, sol.effort, sol.default_effort) == (True, ("low", "ultra"), "medium")
    assert (older.default, older.effort) == (False, ())
    # Not in the home directory, whose project settings are the owner's.
    asked = [cwd for argv, cwd, _env in machine.spawned if "--version" not in argv]
    assert asked == ["/", "/"]


async def test_the_configured_model_is_the_default(machine: LocalMachine, tmp_path: Path) -> None:
    listed = (await listing(tmp_path, model="gpt-5.5").check(machine)).models
    assert [(m.id, m.default) for m in listed] == [("gpt-6.1-sol", False), ("gpt-5.5", True)]
    listed = (await listing(tmp_path, model="own-model").check(machine)).models
    assert [(m.id, m.default) for m in listed][:2] == [("own-model", True), ("gpt-6.1-sol", False)]


async def test_the_default_is_the_one_codex_would_use(
    machine: LocalMachine, tmp_path: Path
) -> None:
    listed = (await listing(tmp_path, "--uses=gpt-5.5").check(machine)).models
    assert [m.id for m in listed if m.default] == ["gpt-5.5"]
    listed = (await listing(tmp_path, "--uses=gpt-6.1-sol").check(machine)).models
    assert [(m.id, m.default_effort) for m in listed if m.default] == [("gpt-6.1-sol", "ultra")]
    listed = (await listing(tmp_path, "--uses=relay-model").check(machine)).models
    assert (listed[0].id, listed[0].default) == ("relay-model", True)


async def test_check_says_whether_the_machine_is_signed_in(
    machine: LocalMachine, tmp_path: Path
) -> None:
    out = await listing(tmp_path, key=False).check(machine)
    assert not out.logged_in and "codex login" in out.detail
    for flags in (["--signed-in"], ["--account=me@example.com"], ["--own-provider"]):
        checked = await listing(tmp_path, *flags, key=False).check(machine)
        assert checked.logged_in and checked.detail == "使用这台机器上的登录"
        assert checked.extra["account"] == ("me@example.com" if "account" in flags[0] else "")
    assert (await listing(tmp_path).check(machine)).detail == "使用 Prakta 中填写的登录"
    assert not (
        await CodexWorker(
            PluginContext(name="codex", settings={"command": str(tmp_path / "nope")})
        ).check(machine)
    ).installed


async def test_a_stored_login_file_is_there_when_codex_is_asked(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = listing(tmp_path)
    engine.context = PluginContext(
        name="codex", settings=engine.context.settings, secrets=AuthFile()
    )
    await engine.check(machine)
    auth = tmp_path / "home" / ".prakta" / "workers" / "codex" / "auth.json"
    assert "stored" in auth.read_text() and auth.stat().st_mode & 0o777 == 0o600


async def test_a_codex_that_lists_nothing_reports_no_models(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = listing(tmp_path, model="own-model")
    (tmp_path / "codex.py").write_text(LISTING_CODEX.split("else:")[0])
    checked = await engine.check(machine)
    assert checked.installed and checked.models == ()
    assert [m.id for m in engine.models()] == ["own-model"]


TURN_CODEX = """
import json, sys
log = open(sys.argv[1], "a", buffering=1)
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if "id" not in message:
        continue
    reply = {}
    if method == "skills/extraRoots/set":
        log.write(json.dumps(message["params"]["extraRoots"]) + "\\n")
    if method in ("thread/start", "thread/resume"):
        reply = {"thread": {"id": "t-1"}}
    if method == "turn/start":
        reply = {"turn": {"id": "turn-1"}}
    if method in ("thread/start", "thread/resume", "turn/start"):
        params = message["params"]
        log.write(json.dumps([method, params.get("model"), params.get("effort")]) + "\\n")
    print(json.dumps({"id": message["id"], "result": reply}), flush=True)
    if method == "turn/start":
        done = {"threadId": "t-1", "turn": {"id": "turn-1", "status": "completed"}}
        print(json.dumps({"method": "turn/completed", "params": done}), flush=True)
"""


async def test_a_changed_model_and_effort_reach_the_next_turn(
    machine: LocalMachine, tmp_path: Path
) -> None:
    script, log = tmp_path / "codex.py", tmp_path / "log"
    script.write_text(TURN_CODEX)
    command = shlex.join([sys.executable, str(script), str(log)])
    engine = CodexWorker(
        PluginContext(name="codex", settings={"command": command}, secrets=Secrets())
    )
    run = await engine.start(
        machine, str(tmp_path), "go", model="gpt-6.1-sol", effort="ultra", read_only=False
    )
    await collect(run, Ended)
    await run.configure(model="gpt-5.5", effort="low")
    assert run.state()["launch"]["model"] == "gpt-5.5"
    await run.say("and now?")
    await collect(run, Ended)
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        ["thread/start", "gpt-6.1-sol", None],
        ["turn/start", "gpt-6.1-sol", "ultra"],
        ["thread/resume", "gpt-5.5", None],
        ["turn/start", "gpt-5.5", "low"],
    ]


async def test_in_the_owners_home_the_shared_skills_come_from_prakta(
    machine: LocalMachine, tmp_path: Path
) -> None:
    skill = tmp_path / "shared" / "notes"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: notes\n---\n")
    script, log = tmp_path / "codex.py", tmp_path / "log"
    script.write_text(TURN_CODEX)
    command = shlex.join([sys.executable, str(script), str(log)])
    engine = CodexWorker(
        PluginContext(
            name="codex",
            settings={"command": command},
            skills=lambda: [str(tmp_path / "shared")],
        )
    )
    run = await engine.start(machine, str(tmp_path), "go", model="", effort=None, read_only=False)
    await collect(run, Ended)
    folder = tmp_path / "home" / ".prakta" / "workers" / "codex" / "prakta-skills"
    assert (folder / "notes" / "SKILL.md").exists()
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        [str(folder)],
        ["thread/start", None, None],
        ["turn/start", None, None],
    ]
    assert not (tmp_path / "home" / ".codex").exists()
    assert not (tmp_path / "home" / ".prakta" / "workers" / "codex" / "home").exists()
