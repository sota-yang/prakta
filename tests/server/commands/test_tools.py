# ruff: noqa: RUF001
"""The commands as a Bot has them: which tools where, and what they do."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from noeta.core.events import ToolFinished
from noeta.testing import reply

from prakta.commands import NOUNS, CommandError
from prakta.routing import place_of
from prakta_sdk import Asked, AskOption, AskQuestion, Ended
from tests.server.api.conftest import ScriptedRun, Sender

from .conftest import Type
from .test_commands import in_group, project, until

IN_MAIN_CHAT = {"start_task", "send_message", "check_progress", "stop_work"}
IN_TASK = {"start_worker", "send_message", "check_progress", "stop_work", "hand_over"}
#: What every Bot has everywhere.
EVERYWHERE = {"Bash", "TaskStop", "Read", "Edit", "Write", "Skill", "WebFetch", "ask_owner"}
#: And what the plugin of this world brings.
PLUGINS_OWN = "demo_card_greet"
THE_REST = "# The rest of Prakta"
#: The commands behind each.
BEHIND = {
    "start_task": ("task start",),
    "start_worker": ("worker start",),
    "send_message": ("task send", "worker send"),
    "check_progress": ("task show", "worker show"),
    "stop_work": ("task stop", "worker stop"),
    "hand_over": ("output add",),
}
#: noeta's own that a Bot is neither offered nor told of.
NOETAS = ("EnterWorktree", "ExitWorktree", "SendMessage", "ListAgents", "AskUserQuestion")


def _parts(request: Any) -> list[str]:
    return [str(part) for part in (request.system, *request.messages)]


def _text(request: Any) -> str:
    return "\n".join(_parts(request))


class Bot:
    """The scripted model behind every Bot. Conversations run side by side, so
    each has a script of its own, found by something said in it."""

    def __init__(self, world: dict[str, Any]) -> None:
        self.c = world["container"]
        self.model = world["model"]
        self.scripts: list[tuple[str, list[Any]]] = []
        self.model.steps[:] = [self._next] * 40

    def does(self, heard: str, *steps: Any) -> None:
        self.scripts.append((heard, list(steps)))

    def _next(self, request: Any) -> Any:
        said = _text(request)
        for heard, steps in self.scripts:
            if heard in said and steps:
                step = steps.pop(0)
                return step(request) if callable(step) else step
        return reply("ok")

    async def offered(self, heard: str) -> tuple[set[str], bool]:
        """What the first turn that hears ``heard`` is offered beyond what is
        there everywhere, and whether it is told of the ``prakta`` command."""

        async def there() -> Any:
            return next((r for r in self.model.requests if heard in _text(r)), None)

        request = await until(there)
        names = {t.name for t in request.tools}
        assert names >= EVERYWHERE
        return names - EVERYWHERE - {PLUGINS_OWN}, THE_REST in _text(request)

    async def results(self, conversation: str) -> list[tuple[str, bool]]:
        task = (await self.c.routing.conversation(conversation))["current_task_id"]
        return [
            (
                "".join(b.get("text", "") for b in e.data["result"]["content"]),
                bool(e.data["result"].get("is_error")),
            )
            for e in await self.c.noeta_host.events(task)
            if e.type == ToolFinished.__name__
        ]

    async def idle(self, conversation: str) -> None:
        async def there() -> bool:
            return (await self.c.sessions.get(conversation))["status"] == "idle"

        await until(there)


async def test_each_kind_of_conversation_has_its_own(world: dict[str, Any]) -> None:
    bot, c = Bot(world), world["container"]
    for channel in await c.routing.active_channels():
        await c.routing.unregister_channel(channel)
    await c.routing.owner_message("IN THE CHAT", agent_id="main")
    assert await bot.offered("IN THE CHAT") == (IN_MAIN_CHAT, True)
    await c.tasks.open("IN A TASK", agent_id="main", title="t")
    assert await bot.offered("IN A TASK") == (IN_TASK, True)
    takes = {
        c.name: {p.name for p in c.params if not p.typed_only}
        for noun in NOUNS.values()
        for c in noun.commands
    }
    schemas = {t.name: t.input_schema for r in bot.model.requests for t in r.tools}
    for name, commands in BEHIND.items():
        assert set(schemas[name]["properties"]) == set().union(*(takes[c] for c in commands))

    # Beside a page the commands stand in what it is told there.
    setup = await c.routing.setup_conversation("plugin-demo_card", "Demo")
    await c.routing.owner_message("BESIDE A PAGE", conversation_id=setup["id"])
    assert await bot.offered("BESIDE A PAGE") == (set(), False)

    # A second Bot can be told something; a chat outside can be written to.
    await c.agents.create_agent("cs", name="客服")
    await c.routing.register_channel("bot", Sender())
    await c.routing.owner_message("WITH A CHANNEL", agent_id="cs")
    assert await bot.offered("WITH A CHANNEL") == (
        IN_MAIN_CHAT | {"tell_bot", "post_to_chat"},
        True,
    )
    await c.tasks.open("ANOTHER TASK", agent_id="main", title="t")
    assert await bot.offered("ANOTHER TASK") == (IN_TASK | {"tell_bot"}, True)

    # With other people it gets nothing that acts as the owner.
    await c.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "main"})
    await in_group(world, "g1", "IN A GROUP", called=True)
    assert await bot.offered("IN A GROUP") == ({"tell_bot", "post_to_chat", "ask_for_task"}, False)

    for request in bot.model.requests:
        assert not [name for name in NOETAS if name in _text(request)]
        assert request.system[0].text.startswith("You are a Bot in Prakta")


async def test_a_call_to_a_tool_it_no_longer_has_is_answered(world: dict[str, Any]) -> None:
    """A conversation from before keeps the calls in its history."""
    bot, c = Bot(world), world["container"]
    look = {"description": "look", "prompt": "look", "subagent_type": "general-purpose"}
    bot.does("GO ON", reply("", ("Agent", look)), reply("ok"))
    await c.routing.owner_message("GO ON", agent_id="main")

    async def told() -> Any:
        return await bot.results("dm-main")

    [(said, failed)] = await until(told)
    assert failed and "Not in Prakta" in said


async def test_a_main_chat_hands_work_to_a_task(world: dict[str, Any]) -> None:
    bot, c = Bot(world), world["container"]
    await c.agents.create_agent("cs", name="客服")
    bot.does(
        "要周报",
        reply("", ("check_progress", {})),
        reply("", ("start_task", {"title": "周报", "prompt": "写三行", "bot": "cs"})),
        reply("开好了。"),
    )
    # It does not get far: what it runs does not end by itself.
    bot.does("写三行", reply("", ("Bash", {"command": "tail -f /dev/null"})))
    await c.routing.owner_message("要周报", agent_id="main")

    async def works() -> Any:
        items = (await c.tasks.list_tasks())["items"]
        return items and any("tail -f" in str(e) for e in await _said(c, items[0])) and items[0]

    task = await until(works)
    assert (task["title"], task["bot_id"], task["asked_in"]) == ("周报", "cs", "dm-main")
    await bot.idle("dm-main")
    nothing, opened = await bot.results("dm-main")
    assert nothing == ("nothing is at work for this conversation", False)
    assert opened[0].startswith(f"opened {task['id']}") and "by itself" in opened[0]

    bot.scripts.insert(
        0,
        (
            "先停下",
            [
                reply("", ("check_progress", {})),
                reply("", ("check_progress", {"id": task["id"], "steps": 1})),
                reply("", ("stop_work", {"id": task["id"]})),
                reply("", ("send_message", {"id": task["id"], "text": "短点", "ask": "a-1"})),
                reply("", ("check_progress", {"id": "task-none"})),
                reply("停了。"),
            ],
        ),
    )
    await c.routing.owner_message("先停下", agent_id="main")

    async def told() -> Any:
        results = await bot.results("dm-main")
        return results[2:] if len(results) == 7 else None

    all_, one, stopped, refused, missing = await until(told)
    assert all_[0].startswith(f"{task['id']}  running  cs  周报")
    assert "tail -f" in one[0] and "写三行" in one[0]
    assert one[0].endswith("End your turn instead of looking again.")
    assert stopped[0].startswith(f"stopped {task['id']}")
    assert refused == ("a task takes no ask", True)
    assert missing[1] and missing[0].startswith("not found")


async def _said(c: Any, task: dict[str, Any]) -> list[dict[str, Any]]:
    return (await c.sessions.entry_page(task["id"]))["items"]


async def test_a_task_does_its_work_by_tools_alone(world: dict[str, Any], tmp_path: Path) -> None:
    bot, c, http = Bot(world), world["container"], world["http"]
    pid = await project(world)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})
    note = tmp_path / "note.md"
    note.write_text("改了什么")

    def answer(request: Any) -> Any:
        worker = re.findall(r"w-[\w-]+", _text(request))[-1]
        return reply("", ("send_message", {"id": worker, "text": "5 分钟"}))

    work = {"title": "重试改成退避", "prompt": "改 app.py", "branch": "retry-backoff"}
    bot.does(
        "改重试",
        reply("", ("start_worker", work)),
        reply("在改了。"),
        # Its question opens a turn.
        answer,
        reply("答了。"),
        # And its report the next.
        reply("", ("check_progress", {})),
        reply("", ("hand_over", {"path": str(note), "title": "说明"})),
        reply("改好了。"),
    )
    task = (await c.tasks.open("改重试", agent_id="main", project_id=pid, title="改重试"))["id"]
    runs = world["worker"].runs
    await until(lambda: _some(runs))
    await bot.idle(task)
    which = AskQuestion(
        question="退避到多久？", options=(AskOption(label="30 秒"), AskOption(label="5 分钟"))
    )
    runs[0].add(Asked(ask_id="q1", questions=(which,)))
    await until(lambda: _some(runs[0].answers))
    assert "5 分钟" in runs[0].answers[0][1]
    heard = _text(next(r for r in bot.model.requests if "退避到多久？" in _text(r)))
    assert "30 秒 / 5 分钟" in heard and "send_message" in heard
    await bot.idle(task)
    runs[0].add(Ended(final_text="改完了"))
    runs[0].close()

    async def done() -> Any:
        found = await c.tasks.get(task)
        return found if (found["state"], found["result"]) == ("done", "改好了。") else None

    finished = await until(done)
    assert [(o["title"], o["version"]) for o in finished["outputs"]] == [("说明", 1)]
    started, answered, all_, handed = await bot.results(task)
    [worker] = finished["workers"]
    assert started[0].startswith(f"started {worker['id']} on {pid}/retry-backoff")
    assert answered[0].startswith(f"answered {worker['id']}: ")
    assert all_[0] == f"{worker['id']}  done  scripted  重试改成退避"
    assert handed[0].startswith("handed over ") and not any(failed for _, failed in (started, all_))


async def _some(items: list[Any]) -> bool:
    return bool(items)


async def test_a_stopped_turn_leaves_no_work_nobody_follows(
    world: dict[str, Any], monkeypatch: Any
) -> None:
    bot, c, http = Bot(world), world["container"], world["http"]
    pid = await project(world)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})
    engine, starting, go_on = world["worker"], asyncio.Event(), asyncio.Event()
    launch = engine.start

    async def slowly(*args: Any, **kwargs: Any) -> Any:
        starting.set()
        await go_on.wait()
        return await launch(*args, **kwargs)

    monkeypatch.setattr(engine, "start", slowly)
    bot.does("改重试", reply("", ("start_worker", {"title": "改", "prompt": "改 app.py"})))
    task = (await c.tasks.open("改重试", agent_id="main", project_id=pid, title="改重试"))["id"]
    async with asyncio.timeout(20):
        await starting.wait()
    stopped = await http.post(f"/api/sessions/{task}/stop")
    assert stopped.status_code == 200, stopped.text
    await bot.idle(task)
    go_on.set()

    # The Worker is there and followed: its report still comes back.
    await until(lambda: _some(engine.runs))
    engine.runs[0].add(Ended(final_text="改完了"))
    engine.runs[0].close()

    async def heard() -> bool:
        return any("改完了" in _text(r) for r in bot.model.requests)

    await until(heard)
    [worker] = (await c.tasks.get(task))["workers"]
    assert worker["status"] == "done"


async def test_a_task_stops_with_all_its_workers(
    world: dict[str, Any], typed: Type, monkeypatch: Any
) -> None:
    bot, c, http = Bot(world), world["container"], world["http"]
    pid = await project(world)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})
    engine, stop = world["worker"], ScriptedRun.stop

    async def in_turn(run: ScriptedRun) -> None:
        if (nth := engine.runs.index(run)) == 1:
            raise RuntimeError("no such process")
        await asyncio.sleep(nth * 0.2)
        await stop(run)

    monkeypatch.setattr(ScriptedRun, "stop", in_turn)
    ones = [
        reply("", ("start_worker", {"title": title, "prompt": "p", "branch": title}))
        for title in "abc"
    ]
    bot.does("改三处", *ones, reply("好。"))
    task = (await c.tasks.open("改三处", agent_id="main", project_id=pid, title="改"))["id"]
    await until(lambda: _some(engine.runs[2:]))
    await bot.idle(task)
    asked = len(bot.model.requests)

    with pytest.raises(CommandError) as raised:
        await typed(f"task stop {task}")
    workers = {w["title"]: w for w in (await c.tasks.get(task))["workers"]}
    first, second, third = (workers[title]["id"] for title in "abc")
    assert str(raised.value).splitlines() == [
        "still at work:",
        f"  {second}: no such process",
        f"stopped: {task}, {first}, {third}",
    ]
    assert [workers[title]["status"] for title in "abc"] == ["cancelled", "running", "cancelled"]
    # Nobody woke the Bot; it reads of it with what it is told next.
    await asyncio.sleep(0.5)
    assert len(bot.model.requests) == asked
    await typed(f"task send {task} --text 接着说")

    async def told() -> bool:
        heard = [_text(r) for r in bot.model.requests if "接着说" in _text(r)]
        return any(f"（Worker 对话 {first}）" in text for text in heard)

    await until(told)
    await bot.idle(task)
    # The one that went on still reports by itself.
    engine.runs[1].add(Ended(final_text="改完了"))
    engine.runs[1].close()

    async def heard() -> bool:
        return any("改完了" in _text(r) for r in bot.model.requests)

    await until(heard)


async def test_what_the_owner_says_while_a_task_stops_is_answered(
    world: dict[str, Any], typed: Type, monkeypatch: Any
) -> None:
    bot, c, http = Bot(world), world["container"], world["http"]
    pid = await project(world)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})
    stopping, stop = asyncio.Event(), ScriptedRun.stop

    async def slowly(run: ScriptedRun) -> None:
        stopping.set()
        await until(lambda: _some([r for r in bot.model.requests if "先等等" in _text(r)]))
        await stop(run)

    monkeypatch.setattr(ScriptedRun, "stop", slowly)
    bot.does("改重试", reply("", ("start_worker", {"title": "改", "prompt": "p"})), reply("好。"))
    task = (await c.tasks.open("改重试", agent_id="main", project_id=pid, title="改重试"))["id"]
    await until(lambda: _some(world["worker"].runs))
    await bot.idle(task)
    over = asyncio.ensure_future(typed(f"task stop {task}"))
    await stopping.wait()
    bot.does("先等等", reply("听你的。"))
    await c.routing.owner_message("先等等", conversation_id=task)
    assert (await over).text.startswith(f"stopped {task} and its Workers")
    await bot.idle(task)
    assert any("听你的。" in str(e) for e in await _said(c, {"id": task}))


@pytest.mark.parametrize("name", ["", "fix-a"])
async def test_a_worker_being_started_when_its_task_stops_does_not_start(
    world: dict[str, Any], typed: Type, monkeypatch: Any, name: str
) -> None:
    bot, c, http = Bot(world), world["container"], world["http"]
    pid = await project(world)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})
    making, go_on = asyncio.Event(), asyncio.Event()
    before = len(await c.projects.list_branches(pid))
    create = c.projects.create_branch

    async def slowly(*args: Any, **kwargs: Any) -> Any:
        making.set()
        await go_on.wait()
        return await create(*args, **kwargs)

    monkeypatch.setattr(c.projects, "create_branch", slowly)
    ask = {"title": "改", "prompt": "改 app.py"}
    bot.does("改重试", reply("", ("start_worker", {**ask, "branch": name})))
    task = (await c.tasks.open("改重试", agent_id="main", project_id=pid, title="改重试"))["id"]
    async with asyncio.timeout(20):
        await making.wait()
    assert (await typed(f"task stop {task}")).text.startswith(f"stopped {task};")
    go_on.set()

    async def there() -> bool:
        return len(await c.projects.list_branches(pid)) > before

    async def done() -> bool:
        return (await c.tasks.get(task))["state"] == "done"

    await until(there)
    await until(done)  # it is written down a moment after the stop has answered
    await asyncio.sleep(0.2)
    assert world["worker"].runs == [] and (await c.tasks.get(task))["workers"] == []
    assert await done()


async def test_a_call_that_cannot_be_says_why(world: dict[str, Any]) -> None:
    bot, c = Bot(world), world["container"]
    bot.does(
        "说一声",
        reply("", ("send_message", {"id": "", "text": ""})),
        reply("", ("SendMessage", {"to": "main", "message": "hi", "summary": "hi"})),
        reply("好。"),
    )
    task = (await c.tasks.open("说一声", agent_id="main", title="t"))["id"]

    async def told() -> Any:
        results = await bot.results(task)
        return results if len(results) == 2 else None

    empty, not_here = await until(told)
    assert empty == ("it needs id and text", True)
    assert not_here[1] and "Not in Prakta" in not_here[0]


def test_the_kind_of_an_older_conversation() -> None:
    """Those opened before it was kept in the task say it by their id."""

    def view(**config: str) -> Any:
        return SimpleNamespace(state=SimpleNamespace(config=config))

    assert place_of(view(prakta_place="setup", prakta_conversation="dm-x")) == "setup"
    kinds = {
        "dm-main": "owner_dm",
        "task-main-0123": "task",
        "job-main-x": "job",
        "chat-main-telegram-0123": "chat",
        "agent-main-cs": "agent",
        "outside-main-cs": "agent",
    }
    assert {id: place_of(view(prakta_conversation=id)) for id in kinds} == kinds
    assert place_of(view()) == ""
