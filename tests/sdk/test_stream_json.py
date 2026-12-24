"""The stream-json client against replayed Claude Code transcripts."""

from __future__ import annotations

import asyncio
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from prakta_sdk import Asked, Ended, Said, StreamJsonClient, StreamSpec, Tool, Usage
from prakta_sdk.events import WorkerEvent
from prakta_sdk.stream_json import classify_result
from prakta_sdk.testing import LocalMachine, replay_command, transcript


@pytest.mark.parametrize(
    ("errors", "subtype", "failure"),
    [
        (
            ["llm_error: HTTP 401 Unauthorized from https://api.example.invalid: bad key"],
            "error_during_execution",
            "auth_expired",
        ),
        (
            ["llm_error: HTTP 429 Too Many Requests from https://api.example.invalid"],
            "error_during_execution",
            "quota",
        ),
        (["[Request interrupted by user]"], "error_during_execution", "interrupted"),
        (["Reached maximum number of turns (1)"], "error_max_turns", "error"),
    ],
)
def test_noeta_result_failures(errors: list[str], subtype: str, failure: str) -> None:
    """Recorded noeta results: errors[] instead of terminal_reason/api_error_status."""
    ended = classify_result({"subtype": subtype, "is_error": True, "result": "", "errors": errors})
    assert ended.failure == failure
    assert ended.message == errors[0]


@pytest.fixture
def machine(tmp_path: Path) -> LocalMachine:
    return LocalMachine(tmp_path / "spool", home=str(tmp_path / "home"))


def spec(name: str, tmp_path: Path, **kw: object) -> StreamSpec:
    return StreamSpec(
        argv=replay_command(transcript(name)),
        cwd=str(tmp_path),
        permission_mode="auto",
        **kw,  # type: ignore[arg-type]
    )


async def collect(client: StreamJsonClient, *, until: type | None = None) -> list[WorkerEvent]:
    events: list[WorkerEvent] = []
    async for item in client.stream():
        events.append(item.event)
        if until is not None and isinstance(item.event, until):
            break
    return events


async def run_to_end(client: StreamJsonClient) -> list[WorkerEvent]:
    return await asyncio.wait_for(collect(client), 20)


async def test_read_edit_permission_allowed(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    session = await client.start(spec("cc-read-edit", tmp_path, prompt="edit notes"))
    assert session

    async def answer() -> None:
        async for item in client.stream():
            if isinstance(item.event, Asked):
                assert item.event.kind == "permission"
                assert item.event.tool_name == "Edit"
                assert item.event.arg["new_string"] == "count = 2"
                await client.answer(item.event.ask_id, "allow")
                return

    answering = asyncio.create_task(answer())
    events = await run_to_end(client)
    await answering

    tools = [e for e in events if isinstance(e, Tool)]
    assert [(t.phase, t.name) for t in tools] == [
        ("start", "Read"),
        ("end", "Read"),
        ("start", "Edit"),
        ("end", "Edit"),
    ]
    assert tools[0].call_id == tools[1].call_id
    usages = [e for e in events if isinstance(e, Usage)]
    assert len(usages) == 3  # one per API reply, not per content block
    assert all(not u.cumulative for u in usages)
    ended = events[-1]
    assert isinstance(ended, Ended)
    assert ended.failure is None and ended.final_text == "done" and ended.exit_code == 0
    assert [e.text for e in events if isinstance(e, Said)] == ["done"]
    argv = machine.spawned[0][0]
    for flag in ("--permission-prompt-tool", "stdio", "--permission-mode", "auto", "--session-id"):
        assert flag in argv
    assert client.finished


async def test_ask_user_question_answered_with_label(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec("cc-askuserquestion", tmp_path, prompt="ask me"))
    events = await asyncio.wait_for(collect(client, until=Asked), 20)
    asked = events[-1]
    assert isinstance(asked, Asked)
    assert asked.kind == "question"
    assert asked.questions[0].question == "Which color do you prefer?"
    assert [o.label for o in asked.questions[0].options] == ["Red", "Blue"]
    await client.answer(asked.ask_id, "Blue")
    events = await run_to_end(client)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "Blue"


async def test_interrupt_while_streaming(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec("cc-interrupt-streaming", tmp_path, prompt="a story"))
    await client.interrupt()
    events = await run_to_end(client)
    assert any(isinstance(e, Said) and e.partial for e in events)
    ended = events[-1]
    assert isinstance(ended, Ended)
    assert ended.failure == "interrupted"
    assert ended.exit_code == 1


async def test_a_stopped_run_does_not_give_its_warnings_as_the_reason(
    machine: LocalMachine, tmp_path: Path
) -> None:
    noisy = "echo 'unknown model: a window is assumed' >&2; sleep 30"
    client = StreamJsonClient(machine)
    await client.start(
        StreamSpec(argv=("sh", "-c", noisy, "sh"), cwd=str(tmp_path), permission_mode="auto")
    )
    await asyncio.sleep(0.3)
    client._stop_wait = 0.1
    await asyncio.wait_for(client.stop(grace=1), 20)
    ended = (await run_to_end(client))[-1]
    assert isinstance(ended, Ended)
    assert (ended.failure, ended.message) == ("interrupted", "stopped")


async def asking(tool: str, machine: LocalMachine, tmp_path: Path, **how: Any) -> StreamJsonClient:
    """A read-only run whose engine asks to use ``tool``, keeps the reply in
    ``reply``, reports and stays until its input ends."""
    request = {"subtype": "can_use_tool", "tool_name": tool, "input": {"file_path": "/elsewhere"}}
    asked = json.dumps({"type": "control_request", "request_id": "r1", "request": request})
    result = json.dumps({"type": "result", "subtype": "success", "result": "the report"})
    engine = (
        f"read prompt; sleep 0.3; echo '{asked}'; read reply; "
        f"echo \"$reply\" >reply; echo '{result}'; cat >/dev/null"
    )
    client = StreamJsonClient(machine)
    await client.start(
        StreamSpec(
            argv=("sh", "-c", engine, "sh"),
            cwd=str(tmp_path),
            prompt="look",
            **(how or {"permission_mode": "plan"}),
        )
    )
    return client


async def test_a_read_only_run_reads_wherever_it_likes(
    machine: LocalMachine, tmp_path: Path
) -> None:
    sandboxed = {"permission_mode": "default", "read_only": True}
    cases = (("Read", "allow"), ("WebFetch", "allow"), ("Write", "deny"))
    for how, (tool, behavior) in itertools.product(({}, sandboxed), cases):
        client = await asking(tool, machine, tmp_path, **how)
        events = await run_to_end(client)
        assert not any(isinstance(e, Asked) for e in events)
        reply = json.loads((tmp_path / "reply").read_text())["response"]["response"]
        assert reply["behavior"] == behavior
        if behavior == "allow":
            assert reply["updatedInput"] == {"file_path": "/elsewhere"}


async def test_a_refusal_that_does_not_arrive_becomes_a_question(
    machine: LocalMachine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await asking("Write", machine, tmp_path)

    async def away(data: bytes | str) -> None:
        raise RuntimeError("the machine is offline")

    assert client._process is not None
    with monkeypatch.context() as offline:
        offline.setattr(client._process, "write", away)
        asked = (await asyncio.wait_for(collect(client, until=Asked), 20))[-1]
    assert isinstance(asked, Asked)
    await client.answer(asked.ask_id, "deny")
    ended = (await run_to_end(client))[-1]
    assert isinstance(ended, Ended) and ended.final_text == "the report"


async def test_a_refusal_to_a_process_that_is_gone_keeps_its_report(
    machine: LocalMachine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await asking("Write", machine, tmp_path)
    process = client._process
    assert process is not None
    write = process.write

    class Gone(Exception):
        code = "process_dead"

    async def gone(data: bytes | str) -> None:
        await write(data)
        raise Gone("the process has exited")

    monkeypatch.setattr(process, "write", gone)
    events = await run_to_end(client)
    assert not any(isinstance(e, Asked) for e in events)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "the report"


async def test_a_refusal_whose_receipt_is_lost_does_not_keep_the_run_open(
    machine: LocalMachine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await asking("Write", machine, tmp_path)
    process = client._process
    assert process is not None
    write = process.write

    async def unconfirmed(data: bytes | str) -> None:
        await write(data)
        raise RuntimeError("the connection broke")

    with monkeypatch.context() as broken:
        broken.setattr(process, "write", unconfirmed)
        asked = (await asyncio.wait_for(collect(client, until=Asked), 20))[-1]
        await asyncio.sleep(0.5)
    assert isinstance(asked, Asked)
    await client.answer(asked.ask_id, "deny")
    ended = (await run_to_end(client))[-1]
    assert isinstance(ended, Ended) and ended.final_text == "the report"


async def test_a_question_from_before_a_restart_is_settled_on_attach(
    machine: LocalMachine, tmp_path: Path
) -> None:
    before = await asking("Write", machine, tmp_path)
    spec = before._spec
    assert spec is not None
    # As an older server left it: asked, stored, and not answered.
    state = before.state() | {
        "asks": {"r1": {"tool_name": "Write", "input": {}, "kind": "permission"}}
    }
    assert before._reader is not None
    before._reader.cancel()
    after = StreamJsonClient(machine)
    await after.attach(spec, state)
    events = await run_to_end(after)
    assert not any(isinstance(e, Asked) for e in events)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "the report"
    assert after.state()["asks"] == {}


async def test_stop_while_permission_prompt_open(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec("cc-interrupt-prompt", tmp_path, prompt="write hello"))
    events = await asyncio.wait_for(collect(client, until=Asked), 20)
    assert isinstance(events[-1], Asked)
    await asyncio.wait_for(client.stop(grace=5), 20)
    events = await run_to_end(client)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.failure == "interrupted"
    assert client.state()["asks"] == {}


async def test_mid_turn_message_is_absorbed(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec("cc-midturn", tmp_path, prompt="sleep 6"))
    events = await asyncio.wait_for(collect(client, until=Tool), 20)
    assert isinstance(events[-1], Tool) and events[-1].name == "Bash"
    await client.say("Also: end your reply with the word STEERED.")
    events = await run_to_end(client)
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text.endswith("STEERED")
    assert sum(isinstance(e, Ended) for e in events) == 1


@pytest.mark.parametrize(
    ("name", "failure"), [("cc-error-401", "auth_expired"), ("cc-error-429", "quota")]
)
async def test_api_errors(machine: LocalMachine, tmp_path: Path, name: str, failure: str) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec(name, tmp_path, prompt="Reply with exactly: ok"))
    events = await run_to_end(client)
    ended = events[-1]
    assert isinstance(ended, Ended)
    assert ended.failure == failure
    assert ended.final_text == ""
    assert "API Error" in ended.message
    assert ended.exit_code == 1
    assert not [e for e in events if isinstance(e, Usage)]


async def test_plan_mode_exit_plan_is_a_permission(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    await client.start(spec("cc-mode-plan", tmp_path, prompt="plan it"))
    titles = []
    async for item in client.stream():
        if isinstance(item.event, Asked):
            titles.append((item.event.tool_name, item.event.title))
            await client.answer(item.event.ask_id, "allow")
        if isinstance(item.event, Ended):
            assert item.event.failure is None
    assert titles[0] == ("ExitPlanMode", "Approve the plan")
    assert titles[1][0] == "Write"


async def test_resume_from_line_after_reconnect(machine: LocalMachine, tmp_path: Path) -> None:
    first = StreamJsonClient(machine)
    await first.start(spec("cc-askuserquestion", tmp_path, prompt="ask me"))
    events = await asyncio.wait_for(collect(first, until=Asked), 20)
    asked = events[-1]
    assert isinstance(asked, Asked)
    position = first.last_index
    line = first._buffer[position - 1].line
    state = first.state()

    second = StreamJsonClient(machine)
    await second.attach(spec("cc-askuserquestion", tmp_path), state, after_line=line)
    await second.answer(asked.ask_id, "Blue")
    resumed = await run_to_end(second)
    assert not any(isinstance(e, Asked) for e in resumed)
    ended = resumed[-1]
    assert isinstance(ended, Ended) and ended.final_text == "Blue"
    await first.wait()


async def test_say_after_end_resumes_the_session(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine)
    session = await client.start(spec("cc-error-401", tmp_path, prompt="Reply with exactly: ok"))
    await run_to_end(client)
    await client.say("Reply with exactly: ok")
    events = await run_to_end(client)
    assert sum(isinstance(e, Ended) for e in events) == 2
    argv = machine.spawned[1][0]
    assert argv[argv.index("--resume") + 1] == session


async def test_explicit_permission_mode_required(machine: LocalMachine, tmp_path: Path) -> None:
    client = StreamJsonClient(machine, dialect="noeta")
    with pytest.raises(ValueError, match="permission mode"):
        await client.start(StreamSpec(argv=["noeta"], cwd=str(tmp_path)))


async def test_input_stays_open_until_the_last_message_is_echoed_and_answered(
    machine: LocalMachine, tmp_path: Path
) -> None:
    def said(message_id: str, text: str) -> dict:
        content = [{"type": "text", "text": text}]
        return {
            "dir": "out",
            "msg": {"type": "assistant", "message": {"id": message_id, "content": content}},
        }

    def result(text: str) -> dict:
        msg = {"type": "result", "subtype": "success", "is_error": False, "result": text}
        return {"dir": "out", "msg": {**msg, "queued_turn_count": 0}}

    script = tmp_path / "late.wire.jsonl"
    records = [
        {"dir": "in", "msg": {"type": "user"}},
        {"dir": "out", "msg": {"type": "system", "subtype": "init", "session_id": "s"}},
        said("m1", "first"),
        {"dir": "sleep", "seconds": 1.0},
        # The engine answers the first message before it takes in the second.
        result("first"),
        {"dir": "sleep", "seconds": 1.0},
        {"dir": "in", "msg": {"type": "user"}},
        said("m2", "second"),
        result("second"),
    ]
    script.write_text("".join(json.dumps(r) + "\n" for r in records))
    client = StreamJsonClient(machine)
    await client.start(
        StreamSpec(
            argv=replay_command(script), cwd=str(tmp_path), permission_mode="auto", prompt="go"
        )
    )
    events: list[WorkerEvent] = []
    closed_after_first: list[bool] = []

    async def drive() -> None:
        async for item in client.stream():
            events.append(item.event)
            if isinstance(item.event, Said) and item.event.text == "first":
                await client.say("and one more thing")
                while client.state()["results"] < 1:
                    await asyncio.sleep(0.02)
                await asyncio.sleep(0.3)
                closed_after_first.append(client.state()["stdin_closed"])

    await asyncio.wait_for(drive(), 20)
    assert closed_after_first == [False]
    assert "--replay-user-messages" in machine.spawned[0][0]
    ended = events[-1]
    assert isinstance(ended, Ended) and ended.final_text == "second"
    assert sum(isinstance(e, Ended) for e in events) == 1 and len(machine.spawned) == 1
    assert client.state()["echoes"] == 2
