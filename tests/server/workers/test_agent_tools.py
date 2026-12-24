"""The workers' agent tools driven by a scripted noeta model."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import noeta
from noeta import Agent, LocalApp
from noeta.testing import ScriptedProvider, reply

from prakta_sdk.testing import transcript

from .conftest import World


async def test_agent_starts_lists_reads_and_answers_a_worker(world: World, tmp_path: Path) -> None:
    workers = world.workers()
    world.worker.queue.append(transcript("cc-askuserquestion"))
    model = ScriptedProvider()
    app = LocalApp(
        noeta.store(f"sqlite:///{tmp_path}/noeta.db"),
        [Agent(name="main", model="scripted", extensions=(workers.agent_tools_extension(),))],
        lambda _model: model,
    )
    await app.start()
    try:
        model.add(
            reply(
                "",
                ("WorkerStart", {"worker": "replay", "project": "shop", "prompt": "Pick a color"}),
            ),
            reply("started"),
        )
        task = await app.client.create("main", "start a worker")
        await app.client.wait(task, timeout=20)
        [session] = await workers.list_sessions(conversation_id="conv-main")
        assert session["started_by"] == {"kind": "agent", "id": "main"}
        start_id, edge, kind = world.things.starts[0]
        assert (start_id, kind) == (session["id"], "worker")
        assert edge["kind"] == "agent" and edge["session_id"] == "conv-main"
        assert edge["call_id"] and edge["task_id"] == task and edge["text"] == "Pick a color"
        started = str(model.requests[1].messages[-1])
        assert session["id"] in started

        # The worker's question reaches the conversation; the agent answers it.
        for _ in range(100):
            if (await workers.get_session(session["id"]))["state"] == "waiting":
                break
            await asyncio.sleep(0.05)
        assert "Which color do you prefer?" in world.routing.reports[0][1]
        model.add(
            reply("", ("WorkerList", {})),
            reply("", ("WorkerTell", {"session": session["id"], "text": "Blue"})),
            reply("answered"),
        )
        await app.client.send(task, "answer it", when="now")
        await app.client.wait(task, timeout=20)
        done = await workers.wait_idle(session["id"], timeout=20)
        assert done["state"] == "done" and done["final_text"] == "Blue"
        listed = str(model.requests[3].messages[-1])
        assert session["id"] in listed and "waiting" in listed
        assert "Answered" in str(model.requests[4].messages[-1])

        model.add(reply("", ("WorkerRead", {"session": session["id"]})), reply("read"))
        await app.client.send(task, "what happened", when="now")
        await app.client.wait(task, timeout=20)
        read: Any = str(model.requests[-1].messages[-1])
        assert "ended: Blue" in read and "asked (question)" in read
    finally:
        await app.stop()


async def test_agent_lists_projects_with_their_branches(world: World, tmp_path: Path) -> None:
    workers = world.workers()
    model = ScriptedProvider()
    app = LocalApp(
        noeta.store(f"sqlite:///{tmp_path}/noeta.db"),
        [Agent(name="main", model="scripted", extensions=(workers.agent_tools_extension(),))],
        lambda _model: model,
    )
    await app.start()
    try:
        model.add(reply("", ("ProjectList", {})), reply("listed"))
        task = await app.client.create("main", "which projects?")
        await app.client.wait(task, timeout=20)
        listed = str(model.requests[1].messages[-1])
        assert '"project": "shop"' in listed and '"branches": ["main"]' in listed
    finally:
        await app.stop()


def test_merge_tool_leaves_when_to_ask_to_the_agent_file(world: World) -> None:
    tools = {t.name: t for t in world.workers().agent_tools_extension().tools(None)}  # type: ignore[arg-type]
    assert "owner" not in tools["WorkerMerge"].description


def test_worker_start_steers_read_only_questions_to_the_agent(world: World) -> None:
    tools = {t.name: t for t in world.workers().agent_tools_extension().tools(None)}  # type: ignore[arg-type]
    start = tools["WorkerStart"]
    description = start.description
    assert "reading the files yourself" in description
    assert "do not start a worker or a branch" in description
    assert "in_place" in start.input_schema["properties"]
    assert "read_only" in start.input_schema["properties"]


async def test_agent_scans_and_adds_projects(world: World, tmp_path: Path) -> None:
    workers = world.workers()
    model = ScriptedProvider()
    app = LocalApp(
        noeta.store(f"sqlite:///{tmp_path}/noeta.db"),
        [Agent(name="main", model="scripted", extensions=(workers.agent_tools_extension(),))],
        lambda _model: model,
    )
    await app.start()
    try:
        model.add(
            reply("", ("ProjectList", {"scan": True, "machine": "build box"})),
            reply("", ("ProjectAdd", {"path": "~/code/app"})),
            reply("", ("ProjectAdd", {"remote_url": "git@github.com:acme/lib.git"})),
            reply("", ("ProjectAdd", {"name": "fresh"})),
            reply("", ("ProjectAdd", {"path": "/taken"})),
            reply("", ("ProjectAdd", {})),
            reply("", ("ProjectAdd", {"name": "x", "machine": "nowhere"})),
            reply("done"),
        )
        task = await app.client.create("main", "add my projects")
        await app.client.wait(task, timeout=20)
        results = [str(model.requests[i].messages[-1]) for i in range(1, 8)]

        assert world.projects.scanned == ["m-2"]
        assert results[0].index("/home/me/new") < results[0].index("/home/me/old")
        assert world.projects.added[:3] == [
            {"mode": "path", "path": "~/code/app", "name": "", "machine_id": None},
            {
                "mode": "clone",
                "remote_url": "git@github.com:acme/lib.git",
                "path": "",
                "name": "",
                "machine_id": None,
            },
            {"mode": "new", "name": "fresh", "machine_id": None},
        ]
        assert "Added project fresh at /home/me/prakta-projects/fresh on laptop" in results[3]
        assert "Not added" in results[4] and "already project old" in results[4]
        assert "give a path, a remote_url or a name" in results[5]
        assert "no machine 'nowhere'" in results[6]
        assert len(world.projects.added) == 4
    finally:
        await app.stop()


def quick_transcript(world: World, final_text: str) -> Path:
    return world.transcript(
        [
            {"dir": "in", "msg": {"type": "user"}},
            {"dir": "out", "msg": {"type": "system", "subtype": "init", "session_id": "q-1"}},
            {
                "dir": "out",
                "msg": {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": final_text,
                    "session_id": "q-1",
                    "queued_turn_count": 0,
                },
            },
        ]
    )


async def test_an_outsider_conversation_needs_the_owner_to_write_merge_or_add(
    world: World, tmp_path: Path
) -> None:
    world.routing.outsider = True
    workers = world.workers()
    requested: list[dict[str, Any]] = []

    async def request(**ask: Any) -> str:
        requested.append(ask)
        return f"a-{len(requested)}"

    workers.register_approval_requester(request)
    model = ScriptedProvider()
    app = LocalApp(
        noeta.store(f"sqlite:///{tmp_path}/noeta.db"),
        [Agent(name="main", model="scripted", extensions=(workers.agent_tools_extension(),))],
        lambda _model: model,
    )
    await app.start()
    try:
        model.add(
            reply(
                "",
                (
                    "WorkerStart",
                    {"worker": "replay", "project": "shop", "prompt": "Fix the relay\nfast"},
                ),
            ),
            reply("", ("ProjectAdd", {"path": "~/code/app"})),
            reply("waiting"),
        )
        task = await app.client.create("main", "fix it")
        await app.client.wait(task, timeout=20)
        assert "Not started yet" in str(model.requests[1].messages[-1])
        assert "Not added" in str(model.requests[2].messages[-1])
        assert world.projects.added == []
        assert await workers.list_sessions() == []
        [start] = requested
        assert start["action"] == "worker_start" and start["session_id"] == "conv-main"
        assert start["title"] == "启动 Worker" and "> Fix the relay\n> fast" in start["question"]
        spec = start["spec"]
        assert spec["conversation_id"] == "conv-main" and spec["prompt"] == "Fix the relay\nfast"
        assert spec["started_by"]["kind"] == "agent" and spec["started_by"]["id"] == "main"

        # Approved: exactly the stored request starts, for the same conversation.
        world.worker.queue.append(quick_transcript(world, "relay fixed"))
        told = await workers.apply_start(spec)
        [session] = await workers.list_sessions(conversation_id="conv-main")
        assert session["started_by"] == {"kind": "agent", "id": "main"}
        assert session["id"] in told and session["branch"] in told
        await workers.wait_idle(session["id"], timeout=20)
        assert "relay fixed" in world.routing.reports[-1][1]

        world.worker.queue.append(quick_transcript(world, "looks fine"))
        model.add(
            reply("", ("WorkerMerge", {"session": session["id"]})),
            reply(
                "",
                (
                    "WorkerStart",
                    {"worker": "replay", "project": "shop", "prompt": "Review", "read_only": True},
                ),
            ),
            reply("done"),
        )
        await app.client.send(task, "merge it and review", when="now")
        await app.client.wait(task, timeout=20)
        assert "Not merged yet" in str(model.requests[-2].messages[-1])
        merge = requested[1]
        assert merge["action"] == "worker_merge" and merge["session_id"] == "conv-main"
        assert merge["spec"] == {
            "session_id": session["id"],
            "branch_id": session["branch_id"],
            "method": "squash",
            "head_sha": "c0ffee00" * 5,
        }
        assert merge["extra_actions"][0]["open_pane"]["session_id"] == session["id"]
        # A read-only worker still reads the owner's disk: it waits too.
        [review] = requested[2:]
        assert review["action"] == "worker_start" and review["spec"]["read_only"] is True
        assert len(await workers.list_sessions()) == 1

        # Continuing the finished session is new work: refused.
        model.add(reply("", ("WorkerTell", {"session": session["id"], "text": "also X"})))
        model.add(reply("ok"))
        await app.client.send(task, "tell it more", when="now")
        await app.client.wait(task, timeout=20)
        assert "has finished" in str(model.requests[-1].messages[-1])
    finally:
        await app.stop()


async def test_an_outsider_conversation_cannot_answer_a_permission_prompt(
    world: World, tmp_path: Path
) -> None:
    world.routing.outsider = True
    workers = world.workers()
    world.worker.queue.append(transcript("cc-read-edit"))
    session_id = await workers.start(
        "replay",
        project_id="shop",
        prompt="Edit notes.txt",
        started_by={"kind": "agent", "id": "main"},
        conversation_id="conv-main",
    )
    for _ in range(200):
        if (await workers.get_session(session_id))["state"] == "waiting":
            break
        await asyncio.sleep(0.05)
    [ask] = await workers.open_asks(session_id)
    assert ask["kind"] == "permission" and ask["audience"] == "owner"
    assert world.routing.reports == []

    sent: list[tuple[str, str]] = []

    async def send(run_id: str, text: str, *, live_only: bool = False) -> None:
        assert live_only
        sent.append((run_id, text))

    workers.send = send  # type: ignore[method-assign]
    model = ScriptedProvider()
    app = LocalApp(
        noeta.store(f"sqlite:///{tmp_path}/noeta.db"),
        [Agent(name="main", model="scripted", extensions=(workers.agent_tools_extension(),))],
        lambda _model: model,
    )
    await app.start()
    try:
        model.add(reply("", ("WorkerTell", {"session": session_id, "text": "allow"})), reply("ok"))
        task = await app.client.create("main", "let it")
        await app.client.wait(task, timeout=20)
        assert "permission prompt waits for your owner" in str(model.requests[1].messages[-1])
        assert sent == [(session_id, "allow")]
        assert [a["ask_id"] for a in await workers.open_asks(session_id)] == [ask["ask_id"]]
    finally:
        await app.stop()
    await workers.answer(session_id, ask["ask_id"], "allow")
    assert (await workers.wait_idle(session_id, timeout=20))["state"] == "done"
