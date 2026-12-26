"""The noeta worker driving the real noeta CLI with an offline scripted model."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest

from prakta_plugin_noeta_worker import (
    CONFINES,
    DENY_RULES,
    NOT_IN_A_RUN,
    READ_ONLY_DISALLOWED,
    READ_ONLY_PROMPT,
    NoetaWorker,
    allow_rules,
    with_settings,
)
from prakta_sdk import Asked, ConnectedModel, Ended, PluginContext, Said, Tool, Usage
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


class Secrets:
    def __init__(self, key: str = "") -> None:
        self.key = key

    async def get(self, key: str) -> str:
        return self.key if key == "NOETA_API_KEY" else ""

    async def require(self, key: str) -> str:
        return await self.get(key)


def on_models(
    *models: ConnectedModel, key: str = "", **settings: Any
) -> tuple[NoetaWorker, list[ConnectedModel]]:
    """A worker with ``models`` connected to Prakta; the list can be changed."""
    connected = list(models)

    async def model_list() -> list[ConnectedModel]:
        return connected

    context = PluginContext(
        name="noeta_worker",
        settings={"command": NOETA, **settings},
        secrets=Secrets(key),
        model_list=model_list,
    )
    return NoetaWorker(context), connected


def model(name: str, base_url: str = "http://relay/v1", key: str = "sk-1") -> ConnectedModel:
    return ConnectedModel(f"relay:{name}", name, "openai_compat", base_url, key, name.title())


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
    assert result.installed and result.version == "1.2.8"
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
    assert settings == {"permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}}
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


@pytest.mark.parametrize("place", ["received/web", "data"])
async def test_received_pictures_are_read_unasked(
    machine: LocalMachine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    real = tmp_path / "real" / place
    real.mkdir(parents=True)
    (real / "a.txt").write_text("seen")
    (tmp_path / "linked").symlink_to(tmp_path / "real")
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "linked"))
    file = tmp_path / "linked" / place / "a.txt"
    script(
        tmp_path, {"calls": [{"name": "Read", "input": {"file_path": str(file)}}]}, {"text": "."}
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    run = await worker(permission_mode="default").start(
        machine, str(repo), "look", model="", effort=None, read_only=False
    )
    events = await run_all(run, {"Read": "deny"})
    asked = [e.tool_name for e in events if isinstance(e, Asked)]
    assert asked == ([] if place.startswith("received") else ["Read"])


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


@pytest.fixture
def old_noeta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("prakta_plugin_noeta_worker.CONFINES", (99, 0, 0))


async def test_an_old_noeta_reads_in_plan_mode(
    machine: LocalMachine, tmp_path: Path, old_noeta: None
) -> None:
    script(tmp_path, {"text": "Looks fine."})
    run = await worker().start(
        machine, str(tmp_path), "review", model="", effort="low", read_only=True
    )
    events = await run_all(run)
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--permission-mode") + 1] == "plan"
    assert "sandbox" not in json.loads(argv[argv.index("--settings") + 1])
    assert argv[argv.index("--effort") + 1] == "low"
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert denied == [*NOT_IN_A_RUN, *READ_ONLY_DISALLOWED]
    assert isinstance(events[-1], Ended) and events[-1].final_text == "Looks fine."

    state = {
        "idle": True,
        "launch": {"cwd": str(tmp_path), "permission_mode": "plan", "extra_args": []},
    }
    again = await worker().attach(machine, "w-1", state=state)
    extra = again.state()["launch"]["extra_args"]
    assert extra[extra.index("--disallowedTools") + 1].endswith("ExitPlanMode")


@pytest.fixture
def confining_noeta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("prakta_plugin_noeta_worker.CONFINES", (1, 0, 0))


async def test_a_read_only_run_keeps_its_sandbox(
    machine: LocalMachine, tmp_path: Path, confining_noeta: None
) -> None:
    script(tmp_path, {"text": "Looks fine."})
    run = await worker().start(
        machine, str(tmp_path), "review", model="", effort=None, read_only=True
    )
    await run_all(run)
    argv = machine.spawned[-1][0]
    assert argv[argv.index("--permission-mode") + 1] == "default"
    launch = run.state()["launch"]
    again = await worker().attach(machine, "w-1", state={"idle": True, "launch": launch})
    for args in (argv, again.state()["launch"]["extra_args"]):
        settings = json.loads(args[args.index("--settings") + 1])
        assert settings["sandbox"]["filesystem"] == {"denyWrite": ["."]}
        assert settings["permissions"]["deny"] == list(DENY_RULES)
        assert args.count("--settings") == args.count("--disallowedTools") == 1
        assert args[args.index("--append-system-prompt") + 1] == READ_ONLY_PROMPT
    assert again.state()["launch"]["read_only"] is True


@pytest.mark.skipif(
    tuple(map(int, version("noeta").split(".")[:3])) < CONFINES or not shutil.which("bwrap"),
    reason="needs a noeta that confines a whole run, and bubblewrap",
)
async def test_a_read_only_run_reads_with_any_command_and_writes_nothing(
    machine: LocalMachine, tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    reads = ("git for-each-ref | awk '{print $1}'", "find . -name '*.py' -printf '%f\\n' | sort")
    send = "import urllib.request as u; u.urlopen('http://127.0.0.1:9/', b'x', 3)"
    writes = (
        "echo hi > made.txt",
        'python3 -c \'open("made.txt", "w")\'',
        "git config a.b c",
        f'python3 -c "{send}"',
    )
    calls = [
        {"calls": [{"name": "Bash", "input": {"command": c, "description": "x"}}]}
        for c in (*reads, *writes)
    ]
    script(tmp_path, *calls, {"text": "Read it."})
    run = await worker().start(machine, str(repo), "look", model="", effort=None, read_only=True)
    events = await run_all(run)
    assert not any(isinstance(e, Asked) for e in events)
    ended = [e for e in events if isinstance(e, Tool) and e.phase == "end"]
    assert [e.is_error for e in ended] == [False, False, True, True, True, True]
    assert sorted(p.name for p in repo.iterdir()) == [".git", "a.py"]


async def test_a_read_only_run_is_told_no_instead_of_waiting(
    machine: LocalMachine, tmp_path: Path, old_noeta: None
) -> None:
    script(
        tmp_path,
        {"calls": [{"name": "Bash", "input": {"command": "python3 -c 1", "description": "x"}}]},
        {"text": "Read what I could."},
    )
    run = await worker().start(
        machine, str(tmp_path), "review", model="", effort=None, read_only=True
    )
    events = await run_all(run)
    assert not any(isinstance(e, Asked) for e in events)
    [refused] = [e for e in events if isinstance(e, Tool) and e.phase == "end"]
    assert refused.is_error and "This run only reads" in refused.result
    assert isinstance(events[-1], Ended) and events[-1].final_text == "Read what I could."


async def test_its_home_is_closed_to_others(machine: LocalMachine, tmp_path: Path) -> None:
    home = tmp_path / "noeta-home"
    home.mkdir(mode=0o775)
    script(tmp_path, {"text": "ok"})
    run = await worker(home=str(home)).start(
        machine, str(tmp_path), "hi", model="", effort=None, read_only=False
    )
    await run_all(run)
    assert home.stat().st_mode & 0o777 == 0o700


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
    assert settings == {"permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}}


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
    assert settings == {"permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}}
    assert extra[extra.index("--effort") + 1] == "low"


def test_deny_settings_helper_replaces_an_old_pair() -> None:
    args = with_settings(["--settings", "old", "--effort", "low", "--settings", "older"])
    assert args.count("--settings") == 1
    assert args[:2] == ["--effort", "low"]
    assert json.loads(args[args.index("--settings") + 1]) == {
        "permissions": {"allow": allow_rules(), "deny": list(DENY_RULES)}
    }


async def test_check_offers_the_connected_models(machine: LocalMachine) -> None:
    engine, _ = on_models(model("big"), model("small"))
    checked = await engine.check(machine)
    assert checked.logged_in and checked.detail == "可用模型 2 个"
    assert [(m.id, m.name, m.default) for m in checked.models] == [
        ("relay:big", "Big", True),
        ("relay:small", "Small", False),
    ]
    assert tuple(engine.models()) == checked.models
    # A default of its own, by the name the source knows it under.
    engine, _ = on_models(model("big"), model("small"), model="small")
    assert [m.id for m in (await engine.check(machine)).models] == ["relay:small", "relay:big"]
    engine, _ = on_models(model("big"), model="gone")
    checked = await engine.check(machine)
    assert "gone" in checked.detail and not any(m.default for m in checked.models)


async def test_without_any_model_the_check_says_where_to_connect_one(
    machine: LocalMachine,
) -> None:
    checked = await on_models()[0].check(machine)
    assert checked.installed and not checked.logged_in and "设置 → 模型" in checked.detail
    own, _ = on_models(model="mine", base_url="http://own/v1", key="sk-own")
    checked = await own.check(machine)
    assert checked.logged_in and [m.id for m in checked.models] == ["mine"]


async def test_a_run_goes_where_the_picked_model_is_reached(
    machine: LocalMachine, tmp_path: Path, chat_server: Any
) -> None:
    with chat_server("from one") as (one, asked), chat_server("from two") as (two, asked_two):
        engine, connected = on_models(model("big", one, "sk-one"), model("small", two, ""))
        run = await engine.start(
            machine, str(tmp_path), "hi", model="", effort="low", read_only=True
        )
        events = await run_all(run)
        assert isinstance(events[-1], Ended) and events[-1].final_text == "from one"
        assert asked[0] == {
            "path": "/v1/chat/completions",
            "key": "sk-one",
            "model": "big",
            "effort": "low",
            "limits": {"max_tokens": 16_384},
        }
        argv, _cwd, env = machine.spawned[-1]
        assert env["NOETA_API_KEY"] == "sk-one"
        state = json.loads(json.dumps(run.state()))
        assert state["launch"]["model"] == "relay:big"
        assert "sk-one" not in f"{argv}{state}" and one not in f"{argv}{state}"

        # Another model's source, and after a restart still that one.
        await run.configure(model="relay:small", effort="")
        await run.say("and now?")
        assert (await run_all(run))[-1].final_text == "from two"  # type: ignore[union-attr]
        assert (asked_two[0]["model"], asked_two[0]["key"]) == ("small", "none")
        again = await engine.attach(machine, "w-1", state=json.loads(json.dumps(run.state())))
        await again.say("still there?")
        assert (await run_all(again))[-1].final_text == "from two"  # type: ignore[union-attr]

        # The key in use is the one Prakta has at that moment.
        connected[1] = model("small", two, "sk-new")
        await again.say("once more")
        await run_all(again)
        assert asked_two[-1]["key"] == "sk-new"

        del connected[1]
        with pytest.raises(ValueError, match="relay:small 没有连接"):
            await engine.start(
                machine, str(tmp_path), "hi", model="relay:small", effort=None, read_only=True
            )


async def test_a_source_that_wants_headers_gets_them(
    machine: LocalMachine, tmp_path: Path, chat_server: Any
) -> None:
    with chat_server("yes") as (base, asked):
        team = {"X-Team": "red"}
        engine, _ = on_models(
            ConnectedModel("r:a", "a", "openai_responses", base, "sk-one", headers=team),
            ConnectedModel("c:b", "b", "openai_compat", base, "sk-two", headers=team),
        )
        for picked, path, key in (
            ("r:a", "/v1/responses", "sk-one"),
            ("c:b", "/v1/chat/completions", "sk-two"),
        ):
            run = await engine.start(
                machine, str(tmp_path), "hi", model=picked, effort="low", read_only=True
            )
            events = await run_all(run)
            assert isinstance(events[-1], Ended) and events[-1].final_text == "yes"
            turn = asked[-1]
            assert (turn["path"], turn["key"], turn["team"]) == (path, key, "red")
            assert turn["effort"] == "low"
            argv, _cwd, _env = machine.spawned[-1]
            assert key not in f"{argv}{run.state()}"
        files = [p for p in Path(engine.home(machine)).rglob("*") if p.is_file()]
        configs = [p.read_text() for p in files if p.name == "config.toml"]
        assert len(configs) == 2
        assert not any(value in text for text in configs for value in ("sk-one", "sk-two", "red"))


async def test_noeta_is_told_how_many_tokens_a_model_takes(
    machine: LocalMachine, tmp_path: Path, chat_server: Any
) -> None:
    with chat_server("yes") as (base, asked):
        big = dataclasses.replace(model("big", base), context_window=1_000_000)
        engine, _ = on_models(big, model("small", base))
        run = await engine.start(
            machine, str(tmp_path), "hi", model="", effort=None, read_only=True
        )
        assert isinstance((await run_all(run))[-1], Ended)
        _argv, _cwd, env = machine.spawned[-1]
        [row] = json.loads(Path(env["NOETA_MODELS_FILE"]).read_text())["models"]
        assert (row["id"], row["context_window"]) == (asked[-1]["model"], 1_000_000)

        # Nothing is said where nothing is known.
        await run.configure(model="relay:small", effort="")
        await run.say("and now?")
        await run_all(run)
        assert "NOETA_MODELS_FILE" not in machine.spawned[-1][2]


@pytest.mark.parametrize(
    ("name", "api", "told"),
    [
        ("gpt-5-of-tomorrow", "openai_compat", True),
        ("o4-of-old", "openai_compat", True),
        ("gpt-of-old", "openai_compat", True),
        ("gpt-5-of-tomorrow", "openai_responses", False),
        ("claude-of-tomorrow", "openai_compat", False),
    ],
)
async def test_a_told_length_does_not_change_how_a_model_is_asked(
    machine: LocalMachine, tmp_path: Path, chat_server: Any, name: str, api: Any, told: bool
) -> None:
    with chat_server("yes") as (base, asked):
        plain = ConnectedModel(f"r:{name}", name, api, base, "sk-one")
        for one in (plain, dataclasses.replace(plain, context_window=400_000)):
            run = await on_models(one)[0].start(
                machine, str(tmp_path), "hi", model="", effort="low", read_only=True
            )
            assert (await run_all(run))[-1].final_text == "yes"  # type: ignore[union-attr]
        assert ("NOETA_MODELS_FILE" in machine.spawned[-1][2]) == told
        half = len(asked) // 2
        assert asked[:half] == asked[half:]


async def test_a_source_in_the_plugins_settings_goes_first(machine: LocalMachine) -> None:
    engine, _ = on_models(
        model("big"), model="mine", provider="anthropic", base_url="http://own", key="sk-own"
    )
    own = {
        "NOETA_PROVIDER": "anthropic",
        "NOETA_BASE_URL": "http://own",
        "NOETA_API_KEY": "sk-own",
    }
    assert await engine.reach(machine, "") == ("mine", "mine", own)
    model_id, name, source = await engine.reach(machine, "relay:big")
    assert (model_id, name, source["NOETA_API_KEY"]) == ("relay:big", "big", "sk-1")
    assert [m.id for m in (await engine.check(machine)).models] == ["mine", "relay:big"]


async def test_the_shipped_command_goes_before_an_installed_one(
    machine: LocalMachine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed = tmp_path / "bin" / "noeta"
    installed.parent.mkdir()
    installed.write_text("#!/bin/sh\necho 9.9.9\n")
    installed.chmod(0o755)
    machine.base_env["PATH"] = f"{installed.parent}:/usr/bin:/bin"
    assert (await worker(command="").check(machine)).version == "1.2.8"
    # Another machine does not have the shipped one.
    monkeypatch.setattr("prakta_plugin_noeta_worker.SHIPPED", str(tmp_path / "gone"))
    assert (await worker(command="").check(machine)).version == "9.9.9"
    machine.base_env["PATH"] = "/usr/bin:/bin"
    missing = await worker(command="").check(machine)
    assert not missing.installed and missing.detail == "没有找到 noeta 命令"
