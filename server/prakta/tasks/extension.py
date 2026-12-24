# ruff: noqa: RUF001
"""What a Bot knows about tasks where it works.

A chat with people other than its owner has none of the tools of
``prakta.commands``: there a Bot asks for a task, and their requests become work
only once the owner agreed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from noeta import ContextPart, Extension, TaskView, ToolContext, ToolOutput, text_output

from prakta.routing import place_of

#: The action an approval ask names.
OPEN_TASK = "open_task"

_WHERE = {
    "owner_dm": """\
# Where you are

This is your main chat with your owner. It is one long conversation that stays readable only when \
it holds talk and nothing else. Decide first what a message asks for:

- **An answer** of a few sentences, or something you look up quickly: answer here.
- **Something made, changed or found out**: a document, plan, template or table however short, a \
page, code, a file, a comparison, the cause of a problem, a chore with several steps. Never do it \
or write it out here. Open a task for it at once with `start_task`, without asking first.

A task cannot see this conversation, so its prompt says everything the work needs. Say in one \
sentence that you opened it and stop there: its result comes back here by itself. When your owner \
adds something to work you opened a task for, pass it on with `send_message` instead of opening \
another one.""",
    "task": """\
# Where you are

You are working in a task: one piece of work your owner follows from start to finish, with \
everything it needs in this conversation. Do it here and do not open another task for it.

- What reading answers, read yourself. Code is changed by a Worker (`start_worker`), on a branch \
of its own; a search through a great many files can go to a read-only one. Do not look into \
something first that a Worker is to look into: start it at once, above all when your owner asked \
for one. Then end your turn: its report comes here by itself. While others are still at work, take \
a report in without retelling it.
- What your owner should look at (a document, a page, a picture, a table) is a file you hand over \
with `hand_over`. A change to it replaces the same output.
- Your last message is the result, all of it: what your owner reads, and what goes back to where \
the task was asked for. Say it once and nothing after it; write down what you want to remember \
before. Workers' ids and branch names mean nothing to your owner: name the work instead.""",
}


class TaskTools(Extension):
    name = "prakta_tasks"

    def __init__(
        self,
        ask_owner: Callable[..., Awaitable[str]],
        *,
        is_outsider: Callable[[Any], bool],
        session_of: Callable[[str], Awaitable[str]],
    ) -> None:
        self._is_outsider = is_outsider
        self._tool = _AskForTask(ask_owner, session_of)

    def context(self, view: TaskView) -> list[ContextPart]:
        root = view.task_id == view.state.root_id
        text = _WHERE.get(place_of(view)) if root else None
        return [ContextPart(text=f"\n{text}")] if text and not self._is_outsider(view) else []

    def tools(self, view: TaskView) -> list[Any]:
        root = view.task_id == view.state.root_id
        return [self._tool] if root and self._is_outsider(view) else []


class _AskForTask:
    name = "ask_for_task"
    read_only = False
    clearable = False
    description = (
        "Ask your owner to let you work on something people in this chat want: changing code, "
        "looking into a problem, writing something longer. Say here that you passed it on. When "
        "the owner agrees, the work runs in a task of its own and its result comes back to this "
        "chat as a new message. Answer plain questions yourself instead."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A few words naming the work."},
            "prompt": {
                "type": "string",
                "description": (
                    "The work, complete on its own: who asks for what, the facts from this chat "
                    "it needs, and what the result should be."
                ),
            },
        },
        "required": ["title", "prompt"],
    }

    def __init__(
        self, ask_owner: Callable[..., Awaitable[str]], session_of: Callable[[str], Awaitable[str]]
    ) -> None:
        self._ask_owner = ask_owner
        self._session_of = session_of

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        title, prompt = str(input["title"]).strip(), str(input["prompt"]).strip()
        if not title or not prompt:
            return text_output("Give both a title and the work itself.", is_error=True)
        conversation = await self._session_of(ctx.root_id)
        call = hashlib.sha256(f"{ctx.task_id}:{ctx.call_id}".encode()).hexdigest()[:16]
        await self._ask_owner(
            action=OPEN_TASK,
            spec={"title": title, "prompt": prompt, "asked_in": conversation},
            session_id=conversation,
            title=f"新建任务：{title}",
            question=f"**有人请求 Bot 执行以下任务，结果会发回该聊天。**\n\n{prompt}",
            refusal=f'Your owner did not agree to "{title}".',
            task_id=ctx.task_id,
            root_task_id=ctx.root_id,
            ask_id=f"a-task-{call}",
        )
        return text_output("Your owner was asked. You will hear back here.")
