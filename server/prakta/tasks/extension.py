# ruff: noqa: RUF001
"""What a Bot knows about tasks where it works.

In its main chat and in a task it opens them with the ``prakta`` command and is
told when. A chat with people other than its owner cannot reach that command:
there it has a tool, and their requests become work only once the owner agreed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from noeta import ContextPart, Extension, TaskView, ToolContext, ToolOutput, text_output

from prakta.routing import PLACE_KEY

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
or write it out here. Open a task for it at once, without asking first:

    "${PRAKTA_CLI:-prakta}" task start --title "…" --prompt "everything the work needs to know"

A task is a conversation of its own that cannot see this one. Say in one sentence that you opened \
it and stop there: its result comes back here by itself. When your owner adds something to work \
you opened a task for, pass it on with `task tell <task id> --text "…"` instead of opening another \
one.""",
    "task": """\
# Where you are

You are working in a task: one piece of work your owner follows from start to finish, with \
everything it needs in this conversation. Do it here, on your own or with Workers, and do not open \
another task for it.

What your owner should look at (a document, a page, a picture, a table) is a file you hand over; \
a path in your message is no use to them:

    "${PRAKTA_CLI:-prakta}" output add <file or folder> --title "…"

A change to it is a new version of the same output (`--replaces <output id>`). End with the result \
in a few sentences. That last message is what your owner reads, and what goes back to where the \
task was asked for.""",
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
        text = _WHERE.get(str(view.state.config.get(PLACE_KEY) or "")) if root else None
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
            title=f"开任务：{title}",
            question=f"**有人想让 Bot 做这件事，做完的结果会回到那个聊天里。**\n\n{prompt}",
            refusal=f'Your owner did not agree to "{title}".',
            task_id=ctx.task_id,
            root_task_id=ctx.root_id,
            ask_id=f"a-task-{call}",
        )
        return text_output("Your owner was asked. You will hear back here.")
