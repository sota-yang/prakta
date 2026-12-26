"""The Claude Code worker against replayed transcripts and a fake ``claude``."""

from __future__ import annotations

import asyncio
import json
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest

from prakta_plugin_claude_code import (
    DENY_RULES,
    NOT_IN_A_RUN,
    READ_ONLY_DISALLOWED,
    ClaudeCodeWorker,
    allow_rules,
    project_dir_name,
    with_settings,
)
from prakta_sdk import Asked, Ended, PluginContext, StreamJsonClient, Usage
from prakta_sdk.testing import LocalMachine, transcript

LIVE_SESSION = {
    "pid": 4242,
    "sessionId": "0f8e6c1a-3b8e-4c55-9d1e-2f7a3c9b1d20",
    "cwd": "/work/shop",
    "startedAt": 1797480000000,
    "version": "2.1.336",
    "kind": "interactive",
    "entrypoint": "cli",
    "name": "fix login",
    "status": "busy",
}


class Secrets:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    async def get(self, key: str) -> str:
        return self.values.get(key, "")

    async def require(self, key: str) -> str:
        return self.values[key]


def worker(
    command: str, secrets: dict[str, str] | None = None, **settings: Any
) -> ClaudeCodeWorker:
    return ClaudeCodeWorker(
        PluginContext(
            name="claude_code",
            settings={"command": command, **settings},
            secrets=Secrets(secrets or {}),
        )
    )


def replay(name: str) -> str:
    return shlex.join([sys.executable, "-m", "prakta_sdk.testing.replay", str(transcript(name))])


@pytest.fixture
def machine(tmp_path: Path) -> LocalMachine:
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": ":".join(sys.path),
        "ANTHROPIC_API_KEY": "leaked-from-daemon",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "KEEP_ME": "yes",
    }
    return LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"), env=env)


@pytest.fixture
def fake_claude(tmp_path: Path) -> str:
    script = tmp_path / "fake-claude"
    script.write_text(
        "#!/bin/sh\n"
        f'env > "{tmp_path}/env.txt"\n'
        'if [ "$1" = "--version" ]; then echo "2.1.336 (Claude Code)"; exit 0; fi\n'
        'if [ "$1" = "auth" ]; then\n'
        '  if [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ]; then\n'
        '    echo \'{"loggedIn": true, "authMethod": "oauth_token"}\'\n'
        '  else echo \'{"loggedIn": false, "authMethod": "none"}\'; fi\n'
        "  exit 0\n"
        "fi\n"
        "exit 2\n"
    )
    script.chmod(0o755)
    return str(script)


async def test_check_reports_version_and_login_with_a_scrubbed_env(
    machine: LocalMachine, fake_claude: str, tmp_path: Path
) -> None:
    result = await worker(fake_claude, {"CLAUDE_CODE_OAUTH_TOKEN": "tok"}).check(machine)
    assert result.installed and result.logged_in
    assert result.version == "2.1.336"
    env = dict(
        line.split("=", 1)
        for line in (tmp_path / "env.txt").read_text().splitlines()
        if "=" in line
    )
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"
    assert env["CLAUDE_CONFIG_DIR"] == f"{tmp_path}/home/.prakta/workers/claude-code"
    assert env["KEEP_ME"] == "yes"
    for gone in ("ANTHROPIC_API_KEY", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "PRAKTA_KEEP"):
        assert gone not in env

    logged_out = await worker(fake_claude).check(machine)
    assert logged_out.installed and not logged_out.logged_in
    assert "claude auth login" in logged_out.detail
    missing = await worker(str(tmp_path / "nope")).check(machine)
    assert not missing.installed and missing.detail == "没有找到 claude 命令"


async def test_without_a_key_the_cli_runs_in_the_owners_folder(
    machine: LocalMachine, tmp_path: Path
) -> None:
    home = f"{tmp_path}/home"
    own = f"{home}/.prakta/workers/claude-code"
    # The default folder is left unnamed; another one of the machine is named.
    assert await worker("claude").environment(machine) == {"PRAKTA_KEEP": ""}
    other = LocalMachine(tmp_path / "s2", home=home, claude_config_dir="~/cc")
    assert (await worker("claude").environment(other))["CLAUDE_CONFIG_DIR"] == f"{home}/cc"

    named = await worker("claude", config_dir="~/mine").environment(machine)
    assert named["CLAUDE_CONFIG_DIR"] == f"{home}/mine"
    keyed = await worker("claude", {"ANTHROPIC_API_KEY": "key"}).environment(other)
    assert keyed["CLAUDE_CONFIG_DIR"] == own and keyed["ANTHROPIC_API_KEY"] == "key"
    # Without a key of its own, an address does not get the owner's login.
    relayed = await worker("claude", base_url="http://relay").environment(machine)
    assert relayed["CLAUDE_CONFIG_DIR"] == own


async def test_a_run_stays_in_the_folder_it_began_in(machine: LocalMachine, tmp_path: Path) -> None:
    home = f"{tmp_path}/home"
    state = {"idle": True, "launch": {"cwd": str(tmp_path), "extra_args": []}}
    begun = {**state, "launch": {**state["launch"], "keep": {"config_dir": f"{home}/.claude"}}}  # type: ignore[dict-item]

    async def goes_on(state: dict[str, Any], **settings: Any) -> dict[str, str]:
        key = {"ANTHROPIC_API_KEY": "key"} if not settings else {}
        run = await worker("claude", key, **settings).attach(machine, "w-1", state=state)
        return dict(run._spec.env)  # type: ignore[attr-defined]

    # A key was filled in since; the transcript is where it was.
    env = await goes_on(begun)
    assert env["ANTHROPIC_API_KEY"] == "key" and "CLAUDE_CONFIG_DIR" not in env
    # An address that came without a key still does not get the owner's login.
    assert "ANTHROPIC_BASE_URL" not in await goes_on(begun, base_url="http://relay")
    # What was running before that was kept ran in Prakta's own folder.
    assert (await goes_on(state))["CLAUDE_CONFIG_DIR"] == f"{home}/.prakta/workers/claude-code"


async def test_nothing_is_written_into_the_owners_folder(
    machine: LocalMachine, tmp_path: Path
) -> None:
    skill = tmp_path / "shared" / "notes"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: notes\n---\n")
    engine = ClaudeCodeWorker(
        PluginContext(
            name="claude_code",
            settings={"command": replay("cc-error-401")},
            secrets=Secrets({}),
            skills=lambda: [str(tmp_path / "shared")],
        )
    )
    run = await engine.start(
        machine, str(tmp_path), "x" * 100_001, model="", effort=None, read_only=False
    )
    async for _ in run.stream():
        pass
    argv, _cwd, env = machine.spawned[-1]
    own = tmp_path / "home" / ".prakta" / "workers" / "claude-code"
    assert "CLAUDE_CONFIG_DIR" not in env
    assert argv[argv.index("--plugin-dir") + 1] == f"{own}/prakta-skills"
    assert sorted(p.name for p in own.iterdir()) == ["prakta-skills", "prompts"]
    assert not (tmp_path / "home" / ".claude").exists()


async def test_found_reads_the_owner_session_dir(machine: LocalMachine, tmp_path: Path) -> None:
    sessions = tmp_path / "home" / ".claude" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "4242.json").write_text(json.dumps(LIVE_SESSION))
    (sessions / "broken.json").write_text("{")
    # A run of Prakta's in the same folder.
    (sessions / "4243.json").write_text(
        json.dumps({**LIVE_SESSION, "pid": 4243, "sessionId": "s-2", "entrypoint": "sdk-cli"})
    )
    [found] = await worker("claude").found(machine)
    assert found.run_id == LIVE_SESSION["sessionId"]
    assert found.cwd == "/work/shop" and found.status == "busy" and found.name == "fix login"
    assert found.started_at.startswith("2026-")
    assert found.extra["pid"] == 4242

    other = LocalMachine(tmp_path / "s2", home=str(tmp_path / "home"), claude_config_dir="~/cc")
    assert await worker("claude").found(other) == []


async def test_run_flags_permission_and_final_cost(machine: LocalMachine, tmp_path: Path) -> None:
    engine = worker(replay("cc-read-edit"), plugin_dirs=f"{tmp_path}/skills\n")
    where = str(tmp_path / "repo")
    Path(where).mkdir()
    run = await engine.start(
        machine, where, "edit notes", model="haiku", effort="low", read_only=False
    )
    assert isinstance(run, StreamJsonClient)
    argv = machine.spawned[0][0]
    assert argv[:2] == ["sh", "-c"]
    for flag, value in (
        ("--permission-mode", "auto"),
        ("--permission-prompt-tool", "stdio"),
        ("--model", "haiku"),
        ("--effort", "low"),
        ("--plugin-dir", f"{tmp_path}/skills"),
        ("--session-id", run.session_id),
    ):
        assert argv[argv.index(flag) + 1] == value
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings == {"permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}}
    assert len([a for a in argv if a == "--settings"]) == 1
    config = tmp_path / "home" / ".claude"
    transcript_file = config / "projects" / project_dir_name(where) / f"{run.session_id}.jsonl"
    transcript_file.parent.mkdir(parents=True)
    cost = {
        "type": "cost-state",
        "totalCostUSD": 0.01,
        "modelUsage": {
            "claude-haiku-5-5": {
                "inputTokens": 12,
                "outputTokens": 300,
                "cacheReadInputTokens": 50000,
                "cacheCreationInputTokens": 6000,
            }
        },
    }
    transcript_file.write_text(json.dumps({"type": "user"}) + "\n" + json.dumps(cost) + "\n")

    events = []
    async for item in run.stream():
        events.append(item.event)
        if isinstance(item.event, Asked):
            await run.answer(item.event.ask_id, "allow")
    final = [e for e in events if isinstance(e, Usage) and e.cumulative]
    assert final == [Usage(12, 300, 50000, 6000, "claude-haiku-5-5", cumulative=True)]
    assert isinstance(events[-1], Ended) and events[-1].final_text == "done"


def programs(machine: LocalMachine, folder: Path, *names: str) -> None:
    """Make a machine that has git and, of what the sandbox needs, ``names``."""
    folder.mkdir()
    for name in names:
        (folder / name).write_text("#!/bin/sh\nexit 0\n")
        (folder / name).chmod(0o755)
    for name in ("sh", "git", "uname", "env", "awk"):
        (folder / name).symlink_to(shutil.which(name) or name)
    machine.base_env["PATH"] = str(folder)


def flag(argv: Sequence[str], name: str) -> str:
    return argv[list(argv).index(name) + 1]


async def test_a_read_only_run_cannot_write_where_the_sandbox_starts(
    machine: LocalMachine, tmp_path: Path
) -> None:
    programs(machine, tmp_path / "bin", "socat", "bwrap")
    repo, linked = tmp_path / "repo", tmp_path / "linked"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    who = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    commit = ["git", *who, "commit", "-q", "--allow-empty", "-m", "x"]
    subprocess.run(commit, cwd=repo, check=True)
    subprocess.run(["git", "worktree", "add", "-q", str(tmp_path / "tree")], cwd=repo, check=True)
    linked.symlink_to(tmp_path / "tree")

    engine = worker(replay("cc-mode-plan"))
    run = await engine.start(machine, str(linked), "look", model="", effort=None, read_only=True)
    argv = machine.spawned[-1][0]
    assert flag(argv, "--permission-mode") == "default"
    assert flag(argv, "--disallowedTools").split(",") == [*NOT_IN_A_RUN, *READ_ONLY_DISALLOWED]
    assert "--allow-dangerously-skip-permissions" not in argv
    box = json.loads(flag(argv, "--settings"))["sandbox"]
    assert box["filesystem"]["denyWrite"] == [str(tmp_path / "tree"), str(repo / ".git")]
    assert box["failIfUnavailable"] and not box["allowUnsandboxedCommands"]
    assert "$TMPDIR" in flag(argv, "--append-system-prompt")
    await run.stop()

    # It stays confined after a restart.
    again = await worker("claude").attach(machine, "w-1", state={**run.state(), "idle": True})
    launch = again.state()["launch"]
    assert launch["read_only"] and launch["permission_mode"] == "default"
    assert json.loads(flag(launch["extra_args"], "--settings"))["sandbox"] == box


async def test_a_read_only_run_only_reads_where_no_sandbox_starts(
    machine: LocalMachine, tmp_path: Path
) -> None:
    programs(machine, tmp_path / "bin", "bwrap")
    engine = worker(replay("cc-mode-plan"))
    run = await engine.start(machine, str(tmp_path), "look", model="", effort=None, read_only=True)
    argv = machine.spawned[-1][0]
    assert flag(argv, "--permission-mode") == "default"
    assert "sandbox" not in json.loads(flag(argv, "--settings"))
    assert "scripts and tests are refused" in flag(argv, "--append-system-prompt")
    assert run.state()["launch"]["read_only"]
    await run.stop()

    # One from when such runs were in plan mode goes on as one that only reads.
    state = {
        "idle": True,
        "launch": {"cwd": str(tmp_path), "permission_mode": "plan", "extra_args": []},
    }
    launch = (await worker("claude").attach(machine, "w-1", state=state)).state()["launch"]
    assert launch["read_only"] and launch["permission_mode"] == "default"
    assert flag(launch["extra_args"], "--disallowedTools").endswith("ExitPlanMode")


#: Speaks as Claude Code does behind a relay that passes no safety check on:
#: refuses a command in ``auto`` and runs it in the mode it is switched to.
UNCHECKED_CLAUDE = """
import json, sys
argv = sys.argv[1:]
mode = argv[argv.index("--permission-mode") + 1]
def say(**m): print(json.dumps(m), flush=True)
def result(text, error): say(type="user", message={"role": "user", "content": [
    {"type": "tool_result", "tool_use_id": "t", "content": text, "is_error": error}]})
say(type="system", subtype="init", session_id="s", model="relay-model")
refused = False
for line in sys.stdin:
    m = json.loads(line)
    if m["type"] == "control_request":
        wanted = m["request"]["mode"]
        ok = wanted != "bypassPermissions" or "--allow-dangerously-skip-permissions" in argv
        mode = wanted if ok else mode
        say(type="control_response", response={"request_id": m["request_id"],
            "subtype": "success" if ok else "error"})
        continue
    say(type="user", isReplay=True, message=m["message"])
    if mode == "auto" and not refused:
        refused = True
        say(type="system", subtype="permission_denied", tool_name="Bash",
            decision_reason_code="auto_mode_no_check_in_session")
        result("Auto mode is unavailable", True)
        continue
    if mode == "auto":
        continue
    result("ran in " + mode, False)
    say(type="result", subtype="success", is_error=False, result="done in " + mode)
    break
"""


async def outcome(run: Any) -> str:
    [ended] = [i.event async for i in run.stream() if isinstance(i.event, Ended)]
    assert ended.failure is None
    return str(ended.final_text)


async def test_a_run_goes_on_where_nothing_checks_its_commands(tmp_path: Path) -> None:
    script = tmp_path / "claude.py"
    script.write_text(UNCHECKED_CLAUDE)
    command = shlex.join([sys.executable, str(script)])
    machine = LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"))
    engine = worker(command, model="relay-model")

    async def start(machine: LocalMachine) -> Any:
        return await engine.start(
            machine, str(tmp_path), "go", model="", effort=None, read_only=False
        )

    run = await start(machine)
    assert flag(machine.spawned[-1][0], "--permission-mode") == "auto"
    assert await outcome(run) == "done in bypassPermissions"
    assert run.state()["launch"]["permission_mode"] == "bypassPermissions"
    # The next one knows, and its rules are the same.
    await outcome(await start(machine))
    argv = machine.spawned[-1][0]
    assert flag(argv, "--permission-mode") == "bypassPermissions"
    assert json.loads(flag(argv, "--settings"))["permissions"]["deny"] == list(DENY_RULES)

    # The CLI lets nobody skip permissions as root: there the Bot is asked.
    engine = worker(command, model="relay-model")
    root = LocalMachine(tmp_path / "s2", home="/root")
    root.write_file = nothing  # type: ignore[method-assign]
    run = await start(root)
    assert "--allow-dangerously-skip-permissions" not in root.spawned[-1][0]
    assert await outcome(run) == "done in acceptEdits"


async def test_leaving_auto_is_tried_again_after_a_write_that_failed(tmp_path: Path) -> None:
    script = tmp_path / "claude.py"
    # The machine is away at the first refusal.
    refusal = UNCHECKED_CLAUDE[UNCHECKED_CLAUDE.index('        say(type="system", subtype="perm') :]
    refusal = refusal[: refusal.index("        result(")]
    script.write_text(UNCHECKED_CLAUDE.replace(refusal, refusal * 2))
    machine = LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"))
    engine = worker(shlex.join([sys.executable, str(script)]))
    run = await engine.start(machine, str(tmp_path), "go", model="", effort=None, read_only=False)
    client = cast(Any, run)
    write, failed = client._write, []

    async def once_away(message: dict[str, Any]) -> None:
        if message["type"] == "control_request" and not failed:
            failed.append(message)
            raise ConnectionError("the machine is away")
        await write(message)

    client._write = once_away
    assert await outcome(run) == "done in bypassPermissions"
    assert failed


async def test_a_run_from_before_bypass_was_allowed_asks_the_bot(tmp_path: Path) -> None:
    script = tmp_path / "claude.py"
    script.write_text(
        UNCHECKED_CLAUDE.replace('"--allow-dangerously-skip-permissions" in argv', "False")
    )
    machine = LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"))
    engine = worker(shlex.join([sys.executable, str(script)]))
    run = await engine.start(machine, str(tmp_path), "go", model="", effort=None, read_only=False)
    assert await outcome(run) == "done in acceptEdits"


async def nothing(*_args: Any, **_kw: Any) -> None:
    pass


async def test_the_tools_no_run_is_offered(machine: LocalMachine, tmp_path: Path) -> None:
    writer = await worker(replay("cc-error-401")).start(
        machine, str(tmp_path), "go", model="", effort=None, read_only=False
    )
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--disallowedTools") + 1].split(",") == list(NOT_IN_A_RUN)
    await writer.stop()

    # One that began before there was a list gets it once.
    launch = {"cwd": str(tmp_path), "permission_mode": "auto"}
    for before in ([], ["--disallowedTools", "Edit", "--plugin-dir", "x"]):
        state = {"idle": True, "launch": {**launch, "extra_args": before}}
        again = await worker("claude").attach(machine, "w-2", state=state)
        extra = again.state()["launch"]["extra_args"]
        assert extra.count("--disallowedTools") == 1 and "Edit" not in extra
        assert ("x" in extra) == ("x" in before)


async def test_long_prompt_goes_through_a_file(machine: LocalMachine, tmp_path: Path) -> None:
    engine = worker(replay("cc-error-401"))
    long_prompt = "x" * 100_001
    run = await engine.start(
        machine, str(tmp_path), long_prompt, model="", effort=None, read_only=False
    )
    async for _ in run.stream():
        pass
    written = list(
        (tmp_path / "home" / ".prakta" / "workers" / "claude-code" / "prompts").iterdir()
    )
    assert len(written) == 1 and written[0].read_text() == long_prompt


async def test_attach_after_restart_answers_the_open_question(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = worker(replay("cc-askuserquestion"), {"ANTHROPIC_API_KEY": "key"})
    run = await engine.start(
        machine, str(tmp_path), "ask", model="haiku", effort=None, read_only=False
    )
    line = 0
    async for item in run.stream():
        line = item.line
        if isinstance(item.event, Asked):
            ask = item.event
            break
    state = json.loads(json.dumps(run.state()))
    assert "key" not in json.dumps(state)  # secrets are never part of the state

    again = await worker(replay("cc-askuserquestion")).attach(machine, "w-1", line, state=state)
    await again.answer(ask.ask_id, "Red")
    events = [item.event async for item in again.stream()]
    assert isinstance(events[-1], Ended) and events[-1].failure is None
    await asyncio.wait_for(run.wait(), 10)  # type: ignore[attr-defined]


async def test_attach_refreshes_deny_settings(machine: LocalMachine, tmp_path: Path) -> None:
    engine = worker("claude")
    state = {
        "idle": True,
        "launch": {
            "cwd": str(tmp_path),
            "permission_mode": "auto",
            "extra_args": ["--settings", '{"permissions": {"deny": ["old"]}}', "--effort", "low"],
        },
    }
    run = await engine.attach(machine, "w-1", state=state)
    extra = run.state()["launch"]["extra_args"]
    assert len([a for a in extra if a == "--settings"]) == 1
    settings = json.loads(extra[extra.index("--settings") + 1])
    assert settings == {"permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}}
    assert extra[extra.index("--effort") + 1] == "low"


def test_received_pictures_may_be_read_through_a_linked_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "home").symlink_to(tmp_path / "real")
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "home"))
    # Claude Code looks for a rule that fits the file with its links followed.
    assert allow_rules() == [
        f"Read(/{tmp_path}/home/received/**)",
        f"Read(/{tmp_path.resolve()}/real/received/**)",
    ]


def test_deny_settings_helper_replaces_an_old_pair() -> None:
    args = with_settings(["--settings", "old", "--effort", "low", "--settings", "older"])
    assert args.count("--settings") == 1
    assert args[:2] == ["--effort", "low"]
    assert json.loads(args[args.index("--settings") + 1]) == {
        "permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}
    }
    # The one given wins over the one an older pair has, which goes as a whole.
    older = json.dumps({"sandbox": {"enabled": False}})
    args = with_settings(["--settings", older], confined={"enabled": True})
    assert json.loads(flag(args, "--settings"))["sandbox"] == {"enabled": True}
    assert len(args) == 2


def test_a_relay_model_is_offered_first_and_default() -> None:
    models = worker("claude", model="relay-model", base_url="http://relay").models()
    assert models[0].id == "relay-model" and models[0].default
    assert [m.id for m in models[1:]] == ["fable", "opus", "sonnet", "haiku"]


#: Answers the CLI's three probes; ``initialize`` as Claude Code 2.1.354 does.
LISTING_CLI = """
import json, sys
if "--version" in sys.argv:
    print("2.1.354 (Claude Code)")
elif "auth" in sys.argv:
    print(json.dumps({"loggedIn": True, "authMethod": "oauth"}))
else:
    applied = {"model": sys.argv[1], "effort": "high"}
    models = [
        {"value": "default", "displayName": "Default", "description": "Opus 5.6 · Best"},
        {"value": "opus", "displayName": "Opus", "supportsEffort": True,
         "resolvedModel": "claude-opus-5-6",
         "description": "Opus 5.6 · For complex work · $4/$20 per Mtok",
         "supportedEffortLevels": ["max", "low", "high", "warp"]},
        {"value": "haiku", "displayName": "Haiku", "description": "Fastest"},
    ]
    print("not json")
    print(json.dumps({"type": "system"}))
    for line in sys.stdin:
        asked = json.loads(line)
        settings = asked["request"]["subtype"] == "get_settings"
        response = {"applied": applied} if settings else {"models": models}
        reply = {"request_id": asked["request_id"], "response": response}
        print(json.dumps({"type": "control_response", "response": reply}), flush=True)
"""


def script(path: Path, body: str, applied: str = "claude-opus-5-6") -> str:
    path.write_text(body)
    return shlex.join([sys.executable, str(path), applied])


async def test_check_lists_the_models_the_cli_offers(machine: LocalMachine, tmp_path: Path) -> None:
    engine = worker(script(tmp_path / "claude.py", LISTING_CLI), model="opus")
    opus, haiku = (await engine.check(machine)).models
    assert (opus.id, opus.name, opus.default) == ("opus", "Opus 5.6", True)
    assert opus.description == "For complex work · $4/$20 per Mtok"
    # Weakest first, and only efforts Prakta knows.
    assert opus.effort == ("low", "high", "max")
    assert (haiku.name, haiku.description, haiku.effort) == ("Haiku", "Fastest", ())


async def test_the_default_is_the_one_the_cli_would_use(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = worker(script(tmp_path / "claude.py", LISTING_CLI))
    opus, haiku = (await engine.check(machine)).models
    assert (opus.default, opus.default_effort, haiku.default) == (True, "high", False)
    # One its list does not have, such as a relay's in the owner's settings.
    engine = worker(script(tmp_path / "claude.py", LISTING_CLI, "relay-model"))
    listed = (await engine.check(machine)).models
    assert [(m.id, m.default) for m in listed] == [
        ("relay-model", True),
        ("opus", False),
        ("haiku", False),
    ]


async def test_the_cli_is_asked_away_from_the_owners_settings(
    machine: LocalMachine, tmp_path: Path
) -> None:
    await worker(script(tmp_path / "claude.py", LISTING_CLI)).check(machine)
    asked = [(argv, cwd) for argv, cwd, _env in machine.spawned if "prakta-claude" in argv]
    asked = [(argv, cwd) for argv, cwd in asked if "--version" not in argv]
    assert len(asked) == 2  # login and models
    assert {cwd for _argv, cwd in asked} == {"/"}


async def test_a_cli_that_lists_nothing_reports_no_models(
    machine: LocalMachine, tmp_path: Path
) -> None:
    silent = LISTING_CLI.split("else:")[0]
    engine = worker(script(tmp_path / "claude.py", silent))
    checked = await engine.check(machine)
    assert checked.installed and checked.logged_in
    assert checked.models == ()
    assert [m.id for m in engine.models()] == ["fable", "opus", "sonnet", "haiku"]
    assert not any(m.default for m in engine.models())


async def test_a_changed_model_and_effort_reach_the_next_turn(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = worker(replay("cc-error-401"))
    run = await engine.start(
        machine, str(tmp_path), "go", model="opus", effort="high", read_only=False
    )
    assert isinstance(run, StreamJsonClient)
    async for item in run.stream():
        if isinstance(item.event, Ended):
            break
    await run.configure(model="haiku", effort="")
    assert run.state()["launch"]["model"] == "haiku"
    await run.say("and now?")
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--model") + 1] == "haiku"
    assert "--effort" not in argv
    assert machine.spawned[0][0].count("--effort") == 1
    await run.stop()


async def test_no_model_picked_runs_the_configured_default(
    machine: LocalMachine, tmp_path: Path
) -> None:
    engine = worker(replay("cc-mode-plan"), model="relay-model", base_url="http://relay")
    run = await engine.start(machine, str(tmp_path), "go", model="", effort=None, read_only=True)
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--model") + 1] == "relay-model"
    await run.stop()

    run = await worker(replay("cc-mode-plan")).start(
        machine, str(tmp_path), "go", model="", effort=None, read_only=True
    )
    assert not {"--model", "--effort"} & set(machine.spawned[-1][0])
    await run.stop()
