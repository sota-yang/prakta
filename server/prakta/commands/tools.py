"""The commands a Bot uses every day, as tools of its own.

A tool is one command, or the same command of a task and a Worker, run over the
app itself: the same checks and the same words as on the command line.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from noeta import ContextPart, Extension, TaskView, ToolContext, ToolOutput, text_output

from prakta.noeta_host import conversation_of
from prakta.routing import place_of

from . import outputs, tasks, workers
from .client import ApiError
from .table import Command, CommandError, Here, Param, Reply
from .text import lines, part

#: Runs in the conversation ``id``, with the folder its shell is in.
Open = Callable[[str, Path], Awaitable[Here]]

_JSON = {str: "string", int: "integer", float: "number", bool: "boolean"}
#: Beside a page a Bot sets something up; that is all it does there.
_SETUP = "setup"
_MAIN_CHAT = "owner_dm"
_TASK = "task"
#: So many Workers that ended are listed beside those at work.
ENDED = 5


def _is_worker(id: str) -> bool:
    return id.startswith("w-")


def _schema(params: list[Param]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for param in params:
        one: dict[str, Any] = {"type": _JSON[param.type]}
        if param.choices:
            one["enum"] = list(param.choices)
        if param.many:
            one = {"type": "array", "items": one}
        properties[param.name] = {**one, "description": param.help}
    return {
        "type": "object",
        "properties": properties,
        "required": [param.name for param in params if param.required],
        "additionalProperties": False,
    }


@dataclass(eq=False)
class CommandTool:
    """One command as a tool, or a task's and a Worker's of the same kind."""

    name: str
    description: str
    open: Open
    command: Command
    #: For a Worker's id, where ``command`` is for a task's.
    for_worker: Command | None = None
    #: What it does without an id.
    without_id: Callable[[Here], Awaitable[Reply]] | None = None
    read_only: bool = False
    clearable: bool = False
    #: The kinds of conversation that do not have it.
    not_in: frozenset[str] = frozenset({_SETUP})
    input_schema: dict[str, Any] = field(init=False)
    _running: set[asyncio.Task[ToolOutput]] = field(init=False, default_factory=set)

    def __post_init__(self) -> None:
        self.input_schema = _schema(self._params())

    def _params(self) -> list[Param]:
        params = {p.name: p for p in self.command.params if not p.typed_only}
        if self.for_worker is None:
            return list(params.values())
        for param in self.for_worker.params:
            if not param.typed_only:
                params.setdefault(param.name, param)
        told = "The task or Worker."
        if self.without_id is not None:
            told += " Without it: all that is at work for this conversation, and what ended last."
        params["id"] = Param("id", told, required=self.without_id is None)
        return list(params.values())

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        """Once begun it goes on to its end when the turn is stopped, as a
        request over the network does: half of a start would leave a Worker
        nobody follows."""
        work = asyncio.ensure_future(self._run(input, ctx))
        self._running.add(work)
        work.add_done_callback(self._running.discard)
        return await asyncio.shield(work)

    async def _run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        given = {name: value for name, value in input.items() if value not in (None, "")}
        needed = [name for name in self.input_schema["required"] if name not in given]
        if needed:
            return text_output(f"it needs {' and '.join(needed)}", is_error=True)
        here = await self.open(conversation_of(ctx.root_id or ctx.task_id), Path(ctx.env.cwd))
        try:
            if self.without_id is not None and "id" not in given:
                reply = await self.without_id(here)
            else:
                reply = await self._for(given).run(here, **given)
        except (ApiError, CommandError) as exc:
            return text_output(str(exc), is_error=True)
        finally:
            if "api" in vars(here):
                await here.api.close()
        return text_output(reply.text)

    def _for(self, given: dict[str, Any]) -> Command:
        if self.for_worker is None:
            return self.command
        command = self.for_worker if _is_worker(str(given["id"])) else self.command
        takes = {param.name for param in command.params}
        if extra := sorted(set(given) - takes):
            raise CommandError(f"a {command.noun} takes no {', '.join(extra)}")
        return command


async def at_work(here: Here) -> Reply:
    """The tasks asked for in this conversation that go on, its Workers at work
    and the last that ended."""
    open_tasks = [
        task
        for state in ("waiting", "running")
        for task in (await here.api.get("/api/tasks", state=state, limit=100))["items"]
        if task.get("asked_in") == here.conversation
    ]
    sessions = (await here.api.get("/api/sessions", kind="worker", include_old="true"))["items"]
    own = [s for s in sessions if s.get("parent_session_id") == here.conversation]
    ended = [s for s in own if s["status"] not in ("running", "waiting")]
    own = [s for s in own if s not in ended[ENDED:]]
    said = [tasks.line(task) for task in open_tasks]
    for session in own:
        said.append(workers.line(session))
        if session["status"] == "waiting":
            asks = await here.api.get(f"/api/sessions/{part(session['id'])}/asks")
            said += map(workers.waiting, asks["items"])
    return Reply(lines(said, none="nothing is at work for this conversation"))


def bot_tools(open: Open) -> tuple[CommandTool, ...]:
    return (
        CommandTool(
            "start_task",
            "Open a task: a piece of work with a conversation of its own, which cannot see this "
            "one. A Bot sets to work on it at once and the result comes back here by itself.",
            open,
            tasks.START,
            not_in=frozenset({_SETUP, _TASK}),
        ),
        CommandTool(
            "start_worker",
            "Start a Worker, a coding engine in a branch of a project, to change or read code. It "
            "sees nothing of this conversation. Its report comes back here by itself, and so "
            "does any question it has: end your turn and do not look after it. Several can work "
            "side by side on branches of their own.",
            open,
            workers.START,
            not_in=frozenset({_SETUP, _MAIN_CHAT}),
        ),
        CommandTool(
            "send_message",
            "Say something in a task or to a Worker: more to do, a correction, or the answer a "
            "Worker waits for. A question takes any text or one of its options; a permission "
            "takes allow or deny first. A Worker that finished goes on with what you send.",
            open,
            tasks.SEND,
            workers.SEND,
        ),
        CommandTool(
            "check_progress",
            "See how far a task or a Worker is: its last steps, what it waits for, its report. "
            "For when your owner asks or something seems wrong, not for waiting.",
            open,
            tasks.SHOW,
            workers.SHOW,
            without_id=at_work,
            read_only=True,
            clearable=True,
        ),
        CommandTool(
            "stop_work",
            "Stop a Worker, or a task with its Workers. Nothing is lost: a message to it goes on "
            "with it.",
            open,
            tasks.STOP,
            workers.STOP,
        ),
        CommandTool(
            "hand_over",
            "Hand your owner a file to look at and comment on: a document, a page, a picture, a "
            "table, or a folder with an index.html as a page. A path in your message is no use "
            "to them. A change to it replaces the same output.",
            open,
            outputs.ADD,
            not_in=frozenset({_SETUP, _MAIN_CHAT}),
        ),
    )


_ELSE = """\
# The rest of Prakta

The `prakta` command in your shell does everything else in Prakta: projects and branches, Bots, \
skills, plugins, automations, channels, past conversations. `prakta` lists it and `prakta <noun>` \
explains a part. It acts as your owner: what cannot be taken back (a merge, a deletion) and what \
answers in their name, only when they asked for it in this conversation."""


class BotTools(Extension):
    """Offers them where they belong: in a Bot's own conversation, never to a
    sub-agent and never with people other than the owner."""

    name = "prakta_commands"

    def __init__(self, open: Open, is_outsider: Callable[[Any], bool]) -> None:
        self._tools = bot_tools(open)
        self._is_outsider = is_outsider

    def _place(self, view: TaskView) -> str:
        """The kind of conversation, when they belong in it at all."""
        if view.task_id != view.state.root_id or self._is_outsider(view):
            return ""
        return place_of(view)

    def context(self, view: TaskView) -> list[ContextPart]:
        # Beside a page the commands are part of what it is told there.
        return [ContextPart(text=f"\n{_ELSE}")] if self._place(view) not in ("", _SETUP) else []

    def tools(self, view: TaskView) -> list[Any]:
        place = self._place(view)
        return [tool for tool in self._tools if place not in tool.not_in] if place else []
