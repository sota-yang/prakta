# ruff: noqa: RUF001
"""Worker sessions through the workers facade."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from prakta.machines import MachineError
from prakta.projects import ProjectError
from prakta.workers import Workers
from prakta_sdk import ModelInfo
from prakta_sdk.testing import transcript

from .conftest import ReplayWorker, World


async def wait_state(world: World, workers, session_id: str, *states: str) -> dict:
    for _ in range(200):
        session = await workers.get_session(session_id)
        if session["state"] in states:
            return session
        await asyncio.sleep(0.05)
    raise AssertionError(f"{session_id} never reached {states}: {session['state']}")


@pytest.fixture
def project_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "prakta-data"
    monkeypatch.setenv("PRAKTA_DATA_DIR", str(data))
    return data


async def started_prompt(world: World, workers: Workers, project_id: str = "shop") -> str:
    """The prompt the engine got for a start on the fixed branch ``feature``."""
    world.worker.queue.append(transcript("cc-error-401"))
    session_id = await workers.start(
        "replay", project_id=project_id, branch="feature", prompt="Fix the API"
    )
    await workers.wait_idle(session_id, timeout=20)
    return world.worker.started[-1]["prompt"]


async def test_project_memory_comes_from_the_configured_data_dir(
    world: World, project_data_dir: Path, tmp_path: Path
) -> None:
    configured = tmp_path / "configured-data"
    (configured / "project-memory").mkdir(parents=True)
    (configured / "project-memory" / "shop.md").write_text("Ship on Fridays.", encoding="utf-8")

    prompt = await started_prompt(world, world.workers(data_dir=configured))

    assert "Ship on Fridays." in prompt


async def test_project_memory_is_opt_in_and_scoped(world: World, project_data_dir: Path) -> None:
    memory_dir = project_data_dir / "project-memory"
    memory_dir.mkdir(parents=True)
    (project_data_dir / "USER.md").write_text("PRIVATE USER VALUE", encoding="utf-8")
    global_memory = project_data_dir / "agents" / "main" / "memory" / "MEMORY.md"
    global_memory.parent.mkdir(parents=True)
    global_memory.write_text("PRIVATE GLOBAL MEMORY VALUE", encoding="utf-8")
    (memory_dir / "other.md").write_text("OTHER PROJECT VALUE", encoding="utf-8")
    workers = world.workers()

    plain = await started_prompt(world, workers)
    assert plain.startswith("Fix the API\n\n") and "branch `feature`" in plain
    assert "Project memory" not in plain
    (memory_dir / "shop.md").write_text("  \n", encoding="utf-8")
    assert await started_prompt(world, workers) == plain
    (project_data_dir / "secret.md").write_text("PRIVATE SECRET VALUE", encoding="utf-8")
    escaping = await started_prompt(world, workers, "../secret")
    assert "Project memory" not in escaping and "PRIVATE SECRET VALUE" not in escaping

    (memory_dir / "shop.md").write_text("Use PostgreSQL for shop.\n", encoding="utf-8")
    combined = await started_prompt(world, workers)
    assert combined.startswith(plain + "\n\n")
    assert "Use PostgreSQL for shop." in combined
    assert "project-memory/shop.md" in combined
    assert "not as the owner's complete personal memory" in combined
    assert "OTHER PROJECT VALUE" not in combined
    assert "USER.md" not in combined
    assert "MEMORY.md" not in combined
    assert "PRIVATE USER VALUE" not in combined
    assert "PRIVATE GLOBAL MEMORY VALUE" not in combined


async def test_project_memory_is_truncated_at_its_limit(
    world: World, project_data_dir: Path
) -> None:
    memory = project_data_dir / "project-memory" / "shop.md"
    memory.parent.mkdir(parents=True)
    limit = 12_000
    memory.write_text("a" * (limit - 1) + "bTAIL", encoding="utf-8")

    prompt = await started_prompt(world, world.workers())

    assert "a" * (limit - 1) + "b\n\n[Project memory truncated at 12000 characters.]" in prompt
    assert "TAIL" not in prompt
    memory.write_text("a" * limit, encoding="utf-8")
    assert "truncated" not in await started_prompt(world, world.workers())


async def test_linked_project_memory_is_refused(world: World, project_data_dir: Path) -> None:
    outside = project_data_dir.parent / "outside"
    outside.mkdir()
    (outside / "shop.md").write_text("OUTSIDE SECRET", encoding="utf-8")
    project_data_dir.mkdir()
    (project_data_dir / "USER.md").write_text("PRIVATE USER VALUE", encoding="utf-8")
    workers = world.workers()
    plain = await started_prompt(world, workers)

    # The project-memory directory itself is a link out of the data dir.
    (project_data_dir / "project-memory").symlink_to(outside)
    assert await started_prompt(world, workers) == plain

    # The file is a link, even to another file inside the data dir.
    (project_data_dir / "project-memory").unlink()
    memory_dir = project_data_dir / "project-memory"
    memory_dir.mkdir()
    (memory_dir / "shop.md").symlink_to(project_data_dir / "USER.md")
    assert await started_prompt(world, workers) == plain


async def test_unreadable_project_memory_is_logged_and_the_worker_starts(
    world: World, project_data_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    memory_dir = project_data_dir / "project-memory"
    memory_dir.mkdir(parents=True)
    workers = world.workers()
    plain = await started_prompt(world, workers)

    with caplog.at_level("WARNING", logger="prakta.projects"):
        (memory_dir / "shop.md").write_bytes(b"\xff\xfe not utf-8")
        assert await started_prompt(world, workers) == plain
        (memory_dir / "shop.md").unlink()
        os.mkfifo(memory_dir / "shop.md")
        assert await started_prompt(world, workers) == plain
        (memory_dir / "shop.md").unlink()
        (memory_dir / "shop.md").mkdir()
        assert await started_prompt(world, workers) == plain

    warnings = [r.getMessage() for r in caplog.records if "project memory" in r.getMessage()]
    assert len(warnings) == 3
    assert all(w.startswith("projects: cannot read project memory for shop") for w in warnings)


@pytest.mark.parametrize("place", ["task", "setup"])
async def test_a_bot_is_told_what_it_has_to_answer_with(world: World, place: str) -> None:
    world.routing.place = place
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    await wait_state(world, workers, session_id, "waiting")
    [(_, text, _)] = world.routing.reports
    # Beside a page it has the command line only.
    assert ("`send_message`" in text) == (place == "task")
    assert (f"`prakta worker send {session_id} --text …`" in text) == (place == "setup")


async def test_start_events_end_and_hand_back(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-read-edit"))
    session_id = await workers.start(
        "replay",
        project_id="shop",
        prompt="Edit notes.txt",
        started_by={"kind": "agent", "id": "main"},
        conversation_id="conv-main",
    )
    session = await wait_state(world, workers, session_id, "waiting")
    assert session["branch"].startswith("edit-notes-txt-")
    assert world.projects.created and world.projects.touched[0] == (session["branch_id"], True)
    assert [(sid, edge.get("session_id"), kind) for sid, edge, kind in world.things.starts] == [
        (session_id, "conv-main", "worker")
    ]
    [ask] = await workers.open_asks()
    assert ask["audience"] == "agent" and ask["tool_name"] == "Edit"
    # The starting agent is asked first.
    conversation, text, cause = world.routing.reports[0]
    assert conversation == "conv-main" and "Edit" in text and cause.ref == session_id

    await workers.answer(session_id, ask["ask_id"], "allow")
    session = await workers.wait_idle(session_id, timeout=20)
    assert session["state"] == "done"
    assert session["final_text"] == "done"
    assert session["open_asks"] == []
    assert session["engine_session_id"]

    events = await workers.events(session_id)
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    kinds = [e["event"]["type"] for e in events]
    assert kinds[-1] == "ended" and "asked" in kinds and kinds.count("usage") == 3
    _, report, cause = world.routing.reports[-1]
    assert (
        report == f"Claude Code「{session['title']}」（{session['branch']}）已完成。\n\ndone\n\n"
        f"（Worker 对话 {session_id}）"
    )
    assert cause.kind == "worker_session"
    assert world.projects.touched[-1] == (session["branch_id"], False)
    # Its changes were counted while it worked and once more at the end.
    assert len(world.projects.synced) >= 2 and set(world.projects.synced) == {session["branch_id"]}

    later = await workers.events(session_id, after_seq=events[-2]["seq"])
    assert [e["event"]["type"] for e in later] == ["ended"]


async def test_owner_session_waits_for_owner_and_just_ends(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", branch="main", prompt="ask")
    # The owner's brief is the start edge's text: the session shows it and its thing is titled.
    assert world.things.starts == [
        (session_id, {"kind": "owner", "id": "owner", "text": "ask"}, "worker")
    ]
    await wait_state(world, workers, session_id, "waiting")
    [ask] = await workers.open_asks(session_id)
    assert ask["audience"] == "owner"
    assert ask["questions"][0]["question"] == "Which color do you prefer?"
    assert world.routing.reports == []
    await workers.answer(session_id, ask["ask_id"], "Blue")
    session = await workers.wait_idle(session_id, timeout=20)
    assert session["state"] == "done" and session["final_text"] == "Blue"
    assert world.routing.reports == []
    assert world.projects.created == []


async def test_a_message_does_not_answer_what_a_worker_waits_for(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", branch="main", prompt="ask")
    await wait_state(world, workers, session_id, "waiting")
    await workers.send(session_id, "quickly please")
    assert (await workers.get_session(session_id))["state"] == "waiting"
    assert len(await workers.open_asks(session_id)) == 1
    await workers.stop(session_id)


async def test_what_a_worker_is_told_is_kept_with_who_said_it(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", branch="main", prompt="ask")
    await wait_state(world, workers, session_id, "waiting")
    before = len(await workers.events(session_id))
    said = [("faster", None), ("and tests", {"kind": "agent", "id": "main"})]
    await asyncio.gather(
        *(workers.send(session_id, text, speaker=by, aside="for you only") for text, by in said)
    )
    told = [r for r in await workers.events(session_id) if r["event"]["type"] == "told"]
    assert {(r["event"]["text"], r["speaker"]["id"]) for r in told} == {
        ("faster", "owner"),
        ("and tests", "main"),
    }
    assert [r["seq"] for r in told] == [before + 1, before + 2]
    await workers.stop(session_id)


async def test_a_message_sees_an_answer_given_at_the_same_moment(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", branch="main", prompt="ask")
    await wait_state(world, workers, session_id, "waiting")
    async with workers.db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.worker_sessions SET open_asks = '{}', state = 'running' WHERE id = %s",
            (session_id,),
        )
        sending = asyncio.create_task(workers.send(session_id, "quickly please"))
        await asyncio.sleep(0.3)
    await sending
    session = await workers.get_session(session_id)
    assert (session["state"], session["open_asks"]) == ("running", [])
    await workers.stop(session_id)


async def test_failure_is_recorded_and_reported(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-error-429"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    session = await workers.wait_idle(session_id, timeout=20)
    assert session["state"] == "failed" and session["failure"] == "quota"
    report = world.routing.reports[-1][1]
    named = f"Claude Code「{session['title']}」（{session['branch']}）"
    assert report.startswith(f"{named}已停止：额度已用尽。\n\n")
    assert report.endswith(f"（Worker 对话 {session_id}）")


async def test_a_worker_that_cannot_start_owes_no_report(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing(*_: Any, **__: Any) -> Any:
        raise RuntimeError("claude: command not found")

    monkeypatch.setattr(world.worker, "start", missing)
    workers = world.workers()
    with pytest.raises(RuntimeError, match="command not found"):
        await workers.start("replay", project_id="shop", prompt="hi", conversation_id="conv-main")
    [session] = await workers.list_sessions(conversation_id="conv-main")
    assert (session["state"], session["handed_back"]) == ("failed", True)
    assert await workers.reconcile_handbacks() == 0 and world.routing.reports == []


async def test_a_worker_whose_events_break_off_is_reported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers = world.workers()
    start = world.worker.start

    async def broken(*args: Any, **kwargs: Any) -> Any:
        run = await start(*args, **kwargs)

        def stream(_after: int) -> Any:
            raise RuntimeError("bad line")

        monkeypatch.setattr(run, "stream", stream)
        return run

    monkeypatch.setattr(world.worker, "start", broken)
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    session = await workers.wait_idle(session_id, timeout=20)
    assert (session["state"], session["handed_back"]) == ("failed", True)
    assert "bad line" in world.routing.reports[-1][1]


async def test_a_report_that_did_not_get_through_is_tried_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prakta.workers.facade.HANDBACK_RETRIES", (0.0, 0.0))
    deliver, tries = world.routing.deliver_report, []

    async def flaky(*args: Any) -> Any:
        tries.append(args)
        if len(tries) < 3:
            raise RuntimeError("database is away")
        return await deliver(*args)

    monkeypatch.setattr(world.routing, "deliver_report", flaky)
    workers = world.workers()
    world.worker.queue.append(transcript("cc-error-429"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    await workers.wait_idle(session_id, timeout=20)
    async with asyncio.timeout(10):
        while not (await workers.get_session(session_id))["handed_back"]:
            await asyncio.sleep(0.01)
    assert len(tries) == 3 and len(world.routing.reports) == 1


async def test_an_old_report_is_not_handed_back_once_the_worker_goes_on(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prakta.workers.facade.HANDBACK_RETRIES", (0.3,))
    deliver, tries = world.routing.deliver_report, []

    async def flaky(conversation: str, text: str, cause: Any) -> Any:
        tries.append(text)
        if len(tries) == 1:
            raise RuntimeError("database is away")
        return await deliver(conversation, text, cause)

    monkeypatch.setattr(world.routing, "deliver_report", flaky)
    workers = world.workers()
    world.worker.queue.append(transcript("cc-error-429"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    await workers.wait_idle(session_id, timeout=20)
    world.worker.next_turn(transcript("cc-askuserquestion"))
    await workers.send(session_id, "go on")
    await wait_state(world, workers, session_id, "waiting")
    await asyncio.sleep(0.4)
    assert len(tries) == 2 and "Which color" in tries[1]
    assert (await workers.get_session(session_id))["handed_back"] is False


async def test_a_worker_whose_process_is_gone_ends_and_can_go_on(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="ask", conversation_id="conv-main"
    )
    await wait_state(world, workers, session_id, "waiting")
    await workers.shutdown()

    async def unknown(process_id: str) -> Any:
        raise MachineError("not_found", f"unknown process {process_id}")

    monkeypatch.setattr(world.machine, "reattach", unknown)
    again = world.workers()
    assert await again.resume_sessions() == [session_id]
    session = await again.get_session(session_id)
    assert (session["state"], session["open_asks"]) == ("failed", [])
    assert (session["handed_back"], await again.open_asks()) == (True, [])
    assert "进程已退出" in world.routing.reports[-1][1]
    await again.stop(session_id)
    await again.shutdown()

    later = world.workers()
    await later.send(session_id, "go on")
    session = await later.wait_idle(session_id, timeout=20)
    assert session["failure"] == "auth_expired"  # what the replayed engine says


async def test_a_worker_cut_off_while_it_was_launched_ends(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    launching = asyncio.Event()

    async def hangs(*_: Any, **__: Any) -> Any:
        launching.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(world.worker, "start", hangs)
    workers = world.workers()
    start = asyncio.create_task(
        workers.start("replay", project_id="shop", prompt="hi", conversation_id="conv-main")
    )
    await launching.wait()
    [session] = await workers.list_sessions(conversation_id="conv-main")
    # Whoever looks for it meanwhile neither ends it nor attaches a second one.
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(workers.attach(session["id"]), 0.2)
    assert (await workers.get_session(session["id"]))["state"] == "running"
    start.cancel()
    await asyncio.gather(start, return_exceptions=True)

    again = world.workers()
    await again.resume_sessions()
    session = await again.get_session(session["id"])
    assert (session["state"], session["handed_back"]) == ("failed", True)
    assert "请重新创建" in world.routing.reports[-1][1]
    with pytest.raises(ValueError, match="请重新创建"):
        await again.send(session["id"], "go on")


async def test_send_continues_an_ended_session(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-error-401"))
    session_id = await workers.start("replay", project_id="shop", prompt="hi")
    await workers.wait_idle(session_id, timeout=20)
    world.worker.next_turn(transcript("cc-askuserquestion"))
    await workers.send(session_id, "ask me again")
    await wait_state(world, workers, session_id, "waiting")
    [ask] = await workers.open_asks(session_id)
    await workers.answer(session_id, ask["ask_id"], "Red")
    session = await workers.wait_idle(session_id, timeout=20)
    assert session["state"] == "done"
    kinds = [e["event"]["type"] for e in await workers.events(session_id)]
    assert kinds.count("ended") == 2
    resumed = world.machine.spawned[-1][0]
    assert resumed[resumed.index("--resume") + 1] == session["engine_session_id"]


async def test_a_model_change_applies_from_the_next_turn(world: World) -> None:
    workers = world.workers()
    world.worker.listed = (
        ModelInfo("big", effort=("low", "high"), default=True),
        ModelInfo("small"),
    )
    await workers.check("replay", "local")
    world.worker.queue.append(transcript("cc-error-401"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", model="big", effort="high"
    )
    await workers.wait_idle(session_id, timeout=20)
    await workers.configure(session_id, model="small")
    session = await workers.get_session(session_id)
    assert (session["model"], session["effort"]) == ("small", "high")
    world.worker.next_turn(transcript("cc-error-401"))
    await workers.send(session_id, "go on")
    await workers.wait_idle(session_id, timeout=20)
    resumed = world.machine.spawned[-1][0]
    assert resumed[resumed.index("--model") + 1] == "small" and "--effort" not in resumed


@pytest.mark.parametrize("model", ["big", ""])
async def test_an_engine_gets_the_nearest_level_it_has(world: World, model: str) -> None:
    workers = world.workers()
    world.worker.listed = (ModelInfo("big", effort=("low", "high"), default=True),)
    await workers.check("replay", "local")
    world.worker.queue.append(transcript("cc-error-401"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", model=model, effort="max"
    )
    await workers.wait_idle(session_id, timeout=20)
    started = world.machine.spawned[-1][0]
    assert started[started.index("--effort") + 1] == "high"
    # What was picked is what the owner sees.
    assert (await workers.get_session(session_id))["effort"] == "max"


async def test_a_connecting_machine_is_asked_for_its_models(world: World) -> None:
    workers = world.workers()
    assert [m["id"] for m in (await workers.list_workers())[0]["models"]] == ["fake-model"]
    world.worker.listed = (ModelInfo("newest", name="Newest 2", default=True),)
    await workers.on_machine_connected("local")
    async with asyncio.timeout(10):
        while (await workers.list_workers())[0]["models"][0]["id"] != "newest":
            await asyncio.sleep(0.01)


async def test_an_engine_that_does_not_answer_keeps_its_last_list(world: World) -> None:
    workers = world.workers()
    assert workers.last_checks("local") == []
    world.worker.listed = (ModelInfo("newest", default=True),)
    await workers.check("replay", "local")
    world.worker.listed = ()
    await workers.check("replay", "local")
    assert [m["id"] for m in (await workers.list_workers())[0]["models"]] == ["newest"]
    [seen] = workers.last_checks("local")
    assert (seen["worker"], seen["installed"]) == ("replay", True)


async def test_restart_attaches_after_the_last_stored_line(world: World) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", prompt="ask")
    await wait_state(world, workers, session_id, "waiting")
    before = await workers.events(session_id)
    await workers.shutdown()  # the server stops; the engine keeps running

    again = world.workers()
    assert await again.resume_sessions() == [session_id]
    [ask] = await again.open_asks(session_id)
    await again.answer(session_id, ask["ask_id"], "Blue")
    session = await again.wait_idle(session_id, timeout=20)
    assert session["state"] == "done" and session["final_text"] == "Blue"
    events = await again.events(session_id)
    assert events[: len(before)] == before
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert [e["event"]["type"] for e in events].count("asked") == 1
    assert len(world.machine.spawned) == 1


async def test_stop_kills_the_process_group(world: World, tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    world.worker.queue.append(
        world.transcript(
            [
                {"dir": "in", "msg": {"type": "user"}},
                {"dir": "spawn", "argv": ["sleep", "60"], "pidfile": str(pidfile)},
                {
                    "dir": "out",
                    "msg": {"type": "system", "subtype": "init", "session_id": "s"},
                },
                {
                    "dir": "out",
                    "msg": {
                        "type": "assistant",
                        "message": {
                            "id": "m1",
                            "model": "m",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "id": "t1",
                                    "name": "Bash",
                                    "input": {"command": "sleep 60"},
                                }
                            ],
                        },
                    },
                },
                {"dir": "sleep", "seconds": 60},
            ]
        )
    )
    workers = world.workers()
    session_id = await workers.start("replay", project_id="shop", prompt="run it")
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text():
            break
        await asyncio.sleep(0.05)
    child = int(pidfile.read_text())
    await asyncio.wait_for(workers.stop(session_id), 30)
    session = await workers.get_session(session_id)
    assert session["state"] == "cancelled"
    events = await workers.events(session_id)
    assert events[-1]["event"]["failure"] == "interrupted"
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("the engine's child survived stop")


async def test_stopping_all_says_which_machine_is_away(world: World) -> None:
    world.worker.queue.append(transcript("cc-askuserquestion"))
    before = world.workers()
    session_id = await before.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    await wait_state(world, before, session_id, "waiting")
    await before.shutdown()
    # Another server that has not seen the machine since.
    workers = world.workers()
    cast(Any, workers.machines).away = True
    async with asyncio.timeout(5):
        why = await workers.stop_all("conv-main")
    assert why == {session_id: "machine local is not connected"}
    cast(Any, workers.machines).away = False
    assert await workers.stop_all("conv-main") == {session_id: ""}
    assert (await workers.get_session(session_id))["state"] == "cancelled"
    assert await workers.stop_all("conv-main") == {}


async def test_one_that_just_ended_wakes_nobody_either(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers = world.workers()
    counting, go_on = asyncio.Event(), asyncio.Event()

    async def slowly(branch_id: str) -> dict[str, Any]:
        counting.set()
        await go_on.wait()
        return {}

    world.worker.queue.append(transcript("cc-read-edit"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="hi", conversation_id="conv-main"
    )
    await wait_state(world, workers, session_id, "waiting")
    [ask] = await workers.open_asks()
    await workers.answer(session_id, ask["ask_id"], "allow")
    told = len(world.routing.reports)
    monkeypatch.setattr(world.projects, "sync_branch_facts", slowly)
    await wait_state(world, workers, session_id, "done")
    stopping = asyncio.create_task(workers.stop_all("conv-main"))
    await asyncio.sleep(0.1)
    assert not stopping.done()
    go_on.set()
    assert await stopping == {session_id: ""}
    assert (await workers.get_session(session_id))["state"] == "done"
    assert len(world.routing.reports) == told
    [(conversation, text)] = world.routing.notes
    assert conversation == "conv-main" and "已完成" in text


async def test_registry_check_and_found(world: World) -> None:
    workers = world.workers()
    names = [w["name"] for w in await workers.list_workers()]
    assert "replay" in names
    checked = await workers.check("replay", "local")
    assert checked["installed"] and checked["version"] == "1.0"
    [found] = await workers.found_terminal_sessions("local")
    assert found["worker"] == "replay" and found["run_id"] == "term-1"


async def test_discover_loads_the_built_in_workers(world: World) -> None:
    workers = world.workers()
    names = {w["name"]: w for w in await workers.discover()}
    assert {"claude_code", "codex", "noeta", "replay"} <= set(names)
    assert all(names[n]["error"] is None for n in ("claude_code", "codex", "noeta"))
    assert any(m["id"] == "sonnet" for m in names["claude_code"]["models"])


async def test_a_reloaded_worker_starts_from_its_own_models(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers = world.workers()
    loaded: list[ReplayWorker] = []

    async def current() -> list[Any]:
        return [SimpleNamespace(name="relay", worker=w) for w in loaded[-1:]]

    def load(*listed: ModelInfo) -> None:
        worker = ReplayWorker(tmp_path)
        worker.name, worker.listed = "relay", listed
        loaded.append(worker)

    async def models() -> list[str]:
        [relay] = [w for w in await workers.list_workers() if w["name"] == "relay"]
        return [m["id"] for m in relay["models"]]

    monkeypatch.setattr(workers.plugins, "workers", current)
    load(ModelInfo("old", default=True))
    await workers.discover()
    await workers.check("relay", "local")
    await workers.discover()
    assert await models() == ["old"]  # the same worker keeps its list
    load()  # its settings were changed, and the engine does not answer
    await workers.discover()
    await workers.check("relay", "local")
    assert await models() == ["fake-model"]


async def test_a_new_branch_name_is_created_on_start(world: World) -> None:
    workers = world.workers()
    world.projects.missing.add("fix-add")
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", prompt="fix", branch="fix-add")
    assert world.projects.created == ["fix-add"]
    assert (await workers.get_session(session_id))["branch"] == "fix-add"
    prompt = world.worker.started[-1]["prompt"]
    assert prompt.startswith("fix\n") and "branch `fix-add`" in prompt
    assert "do not create or switch branches" in prompt


async def test_a_chinese_prompt_gets_a_model_named_branch(world: World) -> None:
    workers = world.workers()
    asked: list[dict] = []

    async def complete(system: str, text: str, **kw: object) -> str:
        asked.append({"text": text, **kw})
        return '{"slug": "Fix Quota Hint for the relay now"}'

    workers.register_completion(complete)
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", prompt="修一下额度提示")
    branch = (await workers.get_session(session_id))["branch"]
    assert branch.startswith("fix-quota-hint-for-") and len(branch) == len("fix-quota-hint-for") + 5
    assert asked[0]["timeout"] == 5.0 and "修一下额度提示" in asked[0]["text"]
    # The workspace starts titled with the run's own title, not the slug.
    assert world.projects.titles[branch] == "修一下额度提示"


async def test_an_unreachable_model_falls_back_to_work(world: World) -> None:
    workers = world.workers()

    async def complete(system: str, text: str, **kw: object) -> str:
        raise TimeoutError

    workers.register_completion(complete)
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", prompt="看看 502")
    assert (await workers.get_session(session_id))["branch"].startswith("work-")


async def test_an_ascii_prompt_names_its_branch_without_the_model(world: World) -> None:
    workers = world.workers()

    async def complete(system: str, text: str, **kw: object) -> str:
        raise AssertionError("the model must not be asked")

    workers.register_completion(complete)
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start("replay", project_id="shop", prompt="修 login 跳转")
    assert (await workers.get_session(session_id))["branch"].startswith("login-")


async def test_in_place_read_only_worker_runs_in_main_checkout(world: World) -> None:
    workers = world.workers()
    checkout = world.projects.root / "shop"
    checkout.mkdir(parents=True, exist_ok=True)
    # No branches row for the default branch: it is the owner's checkout.
    world.projects.missing.add("main")
    world.worker.queue.append(transcript("cc-askuserquestion"))
    session_id = await workers.start(
        "replay", project_id="shop", prompt="explain", read_only=True, in_place=True
    )
    session = await workers.get_session(session_id)
    assert session["branch"] == "main"
    assert session["branch_id"] is None
    assert session["cwd"] == str(checkout)
    assert world.projects.created == []
    started = world.worker.started[-1]
    assert started["where"] == str(checkout) and started["read_only"] is True


async def test_in_place_write_worker_is_refused(world: World) -> None:
    workers = world.workers()
    with pytest.raises(ProjectError) as exc:
        await workers.start("replay", project_id="shop", prompt="edit", in_place=True)
    assert exc.value.code == "invalid"
    assert world.worker.started == []


async def test_in_place_refused_when_default_branch_lives_in_another_worktree(
    world: World,
) -> None:
    workers = world.workers()
    # "main" has a real branch row at a linked worktree path (the fake creates it).
    row = await world.projects.get_branch("shop/main")
    assert row["worktree_path"] != str(world.projects.root / "shop")
    with pytest.raises(ProjectError) as exc:
        await workers.start(
            "replay", project_id="shop", prompt="review", read_only=True, in_place=True
        )
    assert exc.value.code == "conflict"
    assert world.worker.started == []


async def test_a_bot_starts_only_the_engines_it_may_use(world: World) -> None:
    workers = world.workers()
    cast(Any, workers.plugins).off.add(("main", "replay"))
    with pytest.raises(ValueError, match="switched"):
        await workers.start("replay", project_id="shop", prompt="x", conversation_id="conv-main")
    # The owner's own start is not the Bot's.
    assert world.worker.started == []
    await started_prompt(world, workers)
    assert len(world.worker.started) == 1


async def test_a_worker_beside_the_server_can_hand_files_over(
    world: World, project_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRAKTA_CLI", "/opt/prakta")
    monkeypatch.setenv("PRAKTA_URL", "http://127.0.0.1:1")
    workers = world.workers()
    assert '"$PRAKTA_CLI" output add' in await started_prompt(world, workers)
    [session] = await workers.list_sessions()
    machine = world.worker.started[-1]["machine"]
    seen = await machine.spawn(
        ["sh", "-c", "echo $PRAKTA_CLI $PRAKTA_URL $PRAKTA_CONVERSATION_ID $MORE"],
        env={"MORE": "x"},
    )
    said = [line.text async for line in seen.lines()]
    assert said == [f"/opt/prakta http://127.0.0.1:1 {session['id']} x"]

    world.worker.queue.append(transcript("cc-error-401"))
    looking = await workers.start(
        "replay", project_id="shop", branch="feature", prompt="Look", read_only=True
    )
    await workers.wait_idle(looking, timeout=20)
    assert "output add" not in world.worker.started[-1]["prompt"]


async def test_a_file_of_a_workers_directory(world: World, project_data_dir: Path) -> None:
    workers = world.workers()
    await started_prompt(world, workers)
    [session] = await workers.list_sessions()
    Path(session["cwd"], "out").mkdir()
    Path(session["cwd"], "out", "a.md").write_text("hello")
    assert await workers.read_file(session["id"], "out/a.md", limit=10) == b"hello"
    for path, limit in (("out/a.md", 4), ("out", 10), ("b.md", 10)):
        with pytest.raises(ValueError, match=r"larger|no file"):
            await workers.read_file(session["id"], path, limit=limit)
