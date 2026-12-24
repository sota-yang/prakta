# ruff: noqa: RUF001
"""The ``prakta worker/project/schedule`` verbs against a real server.

Exercises ``cli.main`` in a thread (as the agent's shell would) with the
owner token the world fixture already wrote, proving the argparse surface,
env resolution and request bodies line up with the HTTP API.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from prakta import cli
from prakta.config import CONVERSATION_ENV
from prakta_sdk import InboundMessage
from tests.server.machines.harness import free_port


async def _run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = 0
    try:
        await asyncio.to_thread(cli.main, list(argv))
    except SystemExit as exc:
        code = int(exc.code or 0)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


async def _serve(container: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, asyncio.Task[None]]:
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(container.api.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    monkeypatch.setenv("PRAKTA_URL", f"http://127.0.0.1:{port}")
    return server, task


async def test_worker_start_then_stop_via_cli(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    container = world["container"]
    repo = world["repo"]
    project = await container.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(repo)}
    )
    pid = project["id"]
    server, task = await _serve(container, monkeypatch)
    try:
        code, out, err = await _run_cli(
            capsys,
            "worker",
            "start",
            "--project",
            pid,
            "--worker",
            "scripted",
            "--prompt",
            "cli smoke",
            "--json",
        )
        assert code == 0, err
        session_id = json.loads(out)["id"]
        assert session_id.startswith("w-")

        code, out, err = await _run_cli(capsys, "worker", "stop", session_id)
        assert code == 0, err
        assert "stopped" in out
    finally:
        server.should_exit = True
        await task


class _Sender:
    async def send(self, msg: Any) -> str:
        return "out-1"


async def test_worker_create_validates_and_stores_conversation(
    world: dict[str, Any],
) -> None:
    container = world["container"]
    project = await container.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    )
    await container.routing.owner_dm("main")
    await container.routing.register_channel("bot", _Sender())
    await container.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "main"})
    # Not addressed to the bot: the group conversation exists without a turn.
    await container.routing.inbound(
        InboundMessage(
            channel="bot",
            chat_id="g1",
            chat_kind="group",
            sender_id="u-user1",
            sender_name="user1",
            text="大家好",
            message_id="g1-m1",
        )
    )
    group = next(c for c in await container.routing.conversations() if c["place_kind"] == "chat")
    http = world["http"]
    payload = {
        "kind": "worker",
        "worker": "scripted",
        "prompt": "attach me",
        "project_id": project["id"],
        "branch": {"mode": "existing", "name": "main"},
        "read_only": True,
    }

    # An outsider conversation is refused: its starts need the owner's approval.
    for conversation_id in ("", "   ", "dm-does-not-exist", group["id"]):
        response = await http.post(
            "/api/sessions", json={**payload, "conversation_id": conversation_id}
        )
        assert response.status_code == 422, response.text
        assert world["worker"].runs == []

    response = await http.post(
        "/api/sessions",
        json={"kind": "conversation", "prompt": "x", "conversation_id": "dm-main"},
    )
    assert response.status_code == 422, response.text

    # A main chat opens a task for work; Workers are started in there.
    response = await http.post("/api/sessions", json={**payload, "conversation_id": "dm-main"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "needs_task"
    assert "prakta task start" in response.json()["error"]["message"]

    # A continuation segment id is stored as its conversation's own id.
    task_id = (await container.routing.open_task("main", "attach"))["id"]
    response = await http.post("/api/sessions", json={**payload, "conversation_id": f"{task_id}.2"})
    assert response.status_code == 201, response.text
    session = response.json()
    assert session["parent_session_id"] == task_id
    raw = await container.workers.get_session(session["id"])
    assert raw["conversation_id"] == task_id
    await http.post(f"/api/sessions/{session['id']}/stop")


async def test_a_worker_a_bot_starts_with_the_cli_is_part_of_its_task(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    container, http = world["container"], world["http"]
    project = await container.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    )
    task = await container.tasks.open("改重试", agent_id="main", project_id=project["id"])
    monkeypatch.setenv(CONVERSATION_ENV, task["id"])
    server, serving = await _serve(container, monkeypatch)
    try:
        code, out, err = await _run_cli(
            capsys,
            *("worker", "start", "--project", project["id"], "--worker", "scripted"),
            *("--title", "重试改成退避", "--prompt", "项目在 /x，只有一个文件", "--json"),
        )
        assert code == 0, err
        worker = json.loads(out)
        assert (worker["title"], worker["started_by"]["id"]) == ("重试改成退避", "main")
        said = (await http.get(f"/api/sessions/{worker['id']}/entries")).json()["items"][0]
        assert said["speaker"]["id"] == "main"

        thing = await container.things.get(task["id"])
        assert thing["session_ids"] == [task["id"], worker["id"]]
        # The Bot may be done talking; the task is not while the Worker works.
        shown = (await http.get(f"/api/tasks/{task['id']}")).json()
        assert (shown["state"], [w["id"] for w in shown["workers"]]) == ("running", [worker["id"]])
        await http.post(f"/api/sessions/{worker['id']}/stop")
    finally:
        server.should_exit = True
        await serving


async def test_project_list_and_schedule_crud_via_cli(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    container = world["container"]
    server, task = await _serve(container, monkeypatch)
    try:
        code, _, err = await _run_cli(capsys, "project", "list")
        assert code == 0, err

        code, out, err = await _run_cli(
            capsys,
            "schedule",
            "create",
            "--agent",
            "main",
            "--message",
            "cli crud",
            "--cron",
            "0 0 1 1 *",
            "--json",
        )
        assert code == 0, err
        sid = json.loads(out)["id"]

        code, _, err = await _run_cli(capsys, "schedule", "update", sid, "--disable")
        assert code == 0, err
        code, out, err = await _run_cli(capsys, "schedule", "list", "--json")
        assert code == 0, err
        assert any(s["id"] == sid and s["enabled"] is False for s in json.loads(out))

        code, out, err = await _run_cli(capsys, "schedule", "list", "--agent", "main", "--json")
        assert code == 0, err
        assert any(s["id"] == sid for s in json.loads(out))
        code, out, err = await _run_cli(
            capsys, "schedule", "list", "--agent", "no-such-agent", "--json"
        )
        assert code == 0, err
        assert all(s["id"] != sid for s in json.loads(out))

        code, _, err = await _run_cli(capsys, "schedule", "delete", sid, "--json")
        assert code == 0, err
    finally:
        server.should_exit = True
        await task


async def test_agent_ask_and_binding_verbs_via_cli(
    world: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    container = world["container"]
    dm = await container.routing.owner_dm("main")
    bot_ask = await container.asks.ask_owner(
        task_id=dm["id"],
        root_id=dm["id"],
        call_id="c1",
        question="周报发给谁",
        options=[{"label": "团队群"}, {"label": "只给我"}],
    )
    server, task = await _serve(container, monkeypatch)
    try:
        code, out, err = await _run_cli(
            capsys,
            "agent",
            "create",
            "--id",
            "scribe",
            "--name",
            "书记",
            "--description",
            "记东西",
            "--persona",
            "## 你是谁\n记东西。\n",
            "--json",
        )
        assert code == 0, err
        assert json.loads(out)["dm_session_id"]
        code, out, err = await _run_cli(capsys, "agent", "list", "--json")
        assert code == 0, err
        assert {"main", "scribe"} <= {a["id"] for a in json.loads(out)}
        code, out, err = await _run_cli(
            capsys, "agent", "update", "scribe", "--color", "pink", "--description", "记账"
        )
        assert code == 0, err
        info = await container.agents.get_agent("scribe")
        assert (info.color, info.description) == ("pink", "记账")
        persona = tmp_path / "scribe-soul.md"
        persona.write_text("## 你是谁\n记账。\n", "utf-8")
        code, _, err = await _run_cli(
            capsys, "agent", "update", "scribe", "--persona-file", str(persona)
        )
        assert code == 0, err
        soul = await container.agents.read_soul("scribe")
        assert soul.body == "## 你是谁\n记账。\n" and "color: pink" in soul.frontmatter_raw
        code, out, err = await _run_cli(capsys, "agent", "show", "scribe")
        assert code == 0, err
        assert out.startswith("---") and "记账。" in out
        # `show` output written back whole: the unchanged header is dropped, the body lands once.
        persona.write_text(out.rstrip("\n").replace("记账。", "记账和报销。") + "\n", "utf-8")
        code, _, err = await _run_cli(
            capsys, "agent", "update", "scribe", "--persona-file", str(persona)
        )
        assert code == 0, err
        soul = await container.agents.read_soul("scribe")
        assert soul.body == "## 你是谁\n记账和报销。\n" and soul.raw.count("---") == 2
        persona.write_text(out.replace("color: pink", "color: teal"), "utf-8")
        code, _, err = await _run_cli(
            capsys, "agent", "update", "scribe", "--persona-file", str(persona)
        )
        assert code == 1 and "drop the --- header" in err
        code, _, err = await _run_cli(capsys, "agent", "update", "scribe", "--persona", " ")
        assert code == 1 and "--persona is empty" in err
        code, _, err = await _run_cli(capsys, "agent", "create", "--id", "scribe", "--name", "x")
        assert code == 1 and "already exists" in err

        code, out, err = await _run_cli(capsys, "ask", "list")
        assert code == 0, err
        assert bot_ask["id"] in out and "0. 团队群" in out
        code, out, err = await _run_cli(
            capsys, "ask", "answer", bot_ask["id"], "--option-index", "1"
        )
        assert code == 0, err
        assert (await container.asks.get(bot_ask["id"]))["state"] == "answered"
        code, _, err = await _run_cli(capsys, "ask", "answer", bot_ask["id"], "--text", "again")
        assert code == 1 and "already answered" in err

        code, out, err = await _run_cli(
            capsys, "binding", "set", "--channel", "tg", "--chat", "g-1", "--agent", "main"
        )
        assert code == 0, err
        code, out, err = await _run_cli(capsys, "binding", "list", "--json")
        assert code == 0, err
        [bound] = [b for b in json.loads(out) if b.get("chat_id") == "g-1"]
        assert bound["agent_id"] == "main" and bound["wake_mode"] == "mention"
        code, out, err = await _run_cli(
            capsys,
            "binding",
            "set",
            "--channel",
            "tg",
            "--chat",
            "g-1",
            "--agent",
            "scribe",
            "--wake",
            "every_message",
        )
        assert code == 0, err
        code, out, err = await _run_cli(capsys, "binding", "list", "--agent", "scribe")
        assert code == 0, err
        assert bound["id"] in out and "-> scribe" in out and "every_message" in out
        listed = await container.routing.list_bindings()
        assert len([b for b in listed if b["chat_id"] == "g-1"]) == 1
    finally:
        server.should_exit = True
        await task
