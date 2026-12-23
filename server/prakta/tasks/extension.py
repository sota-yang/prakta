# ruff: noqa: RUF001
"""The tool a Bot has in a chat with people other than its owner: their
requests become work only once the owner agreed. Everywhere else a Bot opens
tasks with the ``prakta`` command, which such a chat cannot reach."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from noeta import Extension, TaskView, ToolContext, ToolOutput, text_output

#: The action an approval ask names.
OPEN_TASK = "open_task"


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
