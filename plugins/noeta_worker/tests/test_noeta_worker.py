"""The noeta worker driving the real noeta CLI with an offline scripted model."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from prakta_plugin_noeta_worker import DENY_RULES, NoetaWorker, with_deny_settings
from prakta_sdk import Asked, Ended, PluginContext, Said, Tool, Usage
from prakta_sdk.events import WorkerEvent
from prakta_sdk.testing import LocalMachine

TESTS = Path(__file__).parent
NOETA = str(Path(sys.executable).with_name("noeta"))


@pytest.fixture
def machine(tmp_path: Path) -> LocalMachine:
    provider = tmp_path / "provider"
    dist = provider / "prakta_test_scripted-0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: prakta-test-scripted\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        "[noeta.providers]\nprakta_test_scripted = scripted_model:provider\n"
    )
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"models": [{"id": "scripted", "context_window": 200000}]}))
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "LANG": "C.UTF-8",
        "PYTHONPATH": f"{provider}:{TESTS}",
        "NOETA_PROVIDER": "prakta_test_scripted",
        "NOETA_MODEL": "scripted",
        "NOETA_MODELS_FILE": str(models),
        "PRAKTA_SCRIPT": str(tmp_path / "script.json"),
    }
    return LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"), env=env)


def script(tmp_path: Path, *steps: dict[str, Any]) -> None:
    (tmp_path / "script.json").write_text(json.dumps({"steps": list(steps)}))


def worker(**settings: Any) -> NoetaWorker:
    return NoetaWorker(PluginContext(name="noeta_worker", settings={"command": NOETA, **settings}))


async def run_all(run: Any, answers: dict[str, str] | None = None) -> list[WorkerEvent]:
    events: list[WorkerEvent] = []

    async def drain() -> None:
        async for item in run.stream():
            events.append(item.event)
            if isinstance(item.event, Asked):
                await run.answer(item.event.ask_id, (answers or {}).get(item.event.tool_name, ""))

    await asyncio.wait_for(drain(), 60)
    return events


async def test_check_reports_the_installed_version(machine: LocalMachine) -> None:
    result = await worker().check(machine)
    assert result.installed and result.version == "1.2.5"
    assert not (await worker(command="/nonexistent/noeta").check(machine)).installed


async def test_edit_with_explicit_permission_mode(machine: LocalMachine, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "hello.py").write_text('def greet():\n    return "hello"\n')
    script(
        tmp_path,
        {
            "text": "Reading first.",
            "calls": [{"name": "Read", "input": {"file_path": str(repo / "hello.py")}}],
        },
        {
            "calls": [
                {
                    "name": "Edit",
                    "input": {
                        "file_path": str(repo / "hello.py"),
                        "old_string": '"hello"',
                        "new_string": '"hello, world"',
                    },
                }
            ]
        },
        {"text": "Updated greet()."},
    )
    run = await worker(permission_mode="default").start(
        machine, str(repo), "make it say hello, world", model="", effort=None, read_only=False
    )
    events = await run_all(run, {"Edit": "allow"})
    argv = machine.spawned[0][0]
    assert argv[argv.index("--permission-mode") + 1] == "default"
    assert argv[argv.index("--permission-prompt-tool") + 1] == "stdio"
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings == {"permissions": {"deny": list(DENY_RULES)}}
    assert len([a for a in argv if a == "--settings"]) == 1
    assert len(run.session_id) == 32
    asked = [e for e in events if isinstance(e, Asked)]
    assert [a.tool_name for a in asked] == ["Edit"]
    tools = [(e.phase, e.name) for e in events if isinstance(e, Tool)]
    assert tools == [("start", "Read"), ("end", "Read"), ("start", "Edit"), ("end", "Edit")]
    assert "hello, world" in (repo / "hello.py").read_text()
    assert len([e for e in events if isinstance(e, Usage)]) == 3
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure is None
    assert ended.final_text == "Updated greet()."
    assert any(isinstance(e, Said) and not e.partial for e in events)


async def test_ask_user_question_and_denied_permission(
    machine: LocalMachine, tmp_path: Path
) -> None:
    script(
        tmp_path,
        {
            "calls": [
                {
                    "name": "AskUserQuestion",
                    "input": {
                        "questions": [
                            {
                                "question": "Which style?",
                                "header": "Style",
                                "multiSelect": False,
                                "options": [
                                    {"label": "Formal", "description": "Good day"},
                                    {"label": "Casual", "description": "Hey"},
                                ],
                            }
                        ]
                    },
                }
            ]
        },
        {"calls": [{"name": "Write", "input": {"file_path": str(tmp_path / "x"), "content": "x"}}]},
        {"text": "Casual, and no file."},
    )
    run = await worker(permission_mode="default").start(
        machine, str(tmp_path), "ask", model="", effort=None, read_only=False
    )
    events = await run_all(run, {"AskUserQuestion": "Casual", "Write": "deny"})
    question = next(e for e in events if isinstance(e, Asked))
    assert question.kind == "question" and question.questions[0].question == "Which style?"
    results = [e for e in events if isinstance(e, Tool) and e.phase == "end"]
    assert "Casual" in results[0].result
    assert results[1].is_error and not (tmp_path / "x").exists()
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "Casual, and no file."


async def test_read_only_uses_plan_mode(machine: LocalMachine, tmp_path: Path) -> None:
    script(tmp_path, {"text": "Looks fine."})
    run = await worker().start(
        machine, str(tmp_path), "review", model="", effort="low", read_only=True
    )
    events = await run_all(run)
    argv = machine.spawned[0][0]
    assert argv[argv.index("--permission-mode") + 1] == "plan"
    assert argv[argv.index("--effort") + 1] == "low"
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert denied == ["Edit", "Write", "MultiEdit", "NotebookEdit", "ExitPlanMode"]
    assert isinstance(events[-1], Ended) and events[-1].final_text == "Looks fine."

    state = {
        "idle": True,
        "launch": {"cwd": str(tmp_path), "permission_mode": "plan", "extra_args": []},
    }
    again = await worker().attach(machine, "w-1", state=state)
    extra = again.state()["launch"]["extra_args"]
    assert extra[extra.index("--disallowedTools") + 1].endswith("ExitPlanMode")


async def test_stop_interrupts_the_turn(machine: LocalMachine, tmp_path: Path) -> None:
    script(tmp_path, {"text": "slow", "sleep": 30})
    run = await worker().start(
        machine, str(tmp_path), "take your time", model="", effort=None, read_only=False
    )
    await asyncio.sleep(1.0)
    await asyncio.wait_for(run.stop(), 30)
    events = await run_all(run)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure == "interrupted"


async def test_resume_continues_the_same_session(machine: LocalMachine, tmp_path: Path) -> None:
    script(tmp_path, {"text": "first"}, {"text": "second"})
    run = await worker().start(
        machine, str(tmp_path), "one", model="", effort=None, read_only=False
    )
    first = await run_all(run)
    assert isinstance(first[-1], Ended) and first[-1].final_text == "first"
    await run.say("two")
    events = await run_all(run)
    assert isinstance(events[-1], Ended) and events[-1].final_text == "second"
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--resume") + 1] == run.session_id
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings == {"permissions": {"deny": list(DENY_RULES)}}


async def test_attach_refreshes_deny_settings(machine: LocalMachine, tmp_path: Path) -> None:
    state = {
        "idle": True,
        "launch": {
            "cwd": str(tmp_path),
            "permission_mode": "auto",
            "extra_args": ["--settings", '{"permissions": {"deny": ["old"]}}', "--effort", "low"],
        },
    }
    run = await worker().attach(machine, "w-1", state=state)
    extra = run.state()["launch"]["extra_args"]
    assert len([a for a in extra if a == "--settings"]) == 1
    settings = json.loads(extra[extra.index("--settings") + 1])
    assert settings == {"permissions": {"deny": list(DENY_RULES)}}
    assert extra[extra.index("--effort") + 1] == "low"


def test_deny_settings_helper_replaces_an_old_pair() -> None:
    args = with_deny_settings(["--settings", "old", "--effort", "low", "--settings", "older"])
    assert args.count("--settings") == 1
    assert args[:2] == ["--effort", "low"]
    assert json.loads(args[args.index("--settings") + 1]) == {
        "permissions": {"deny": list(DENY_RULES)}
    }
