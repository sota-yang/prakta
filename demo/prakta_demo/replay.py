"""The demo's model: replies come from queues the seed steps fill.

Every demo model name is served by this one instance (see ``setup``). A seed
step queues an agent's next replies (``agent=`` picks that agent's queue; the
shared queue serves whoever calls next), delivers the message that wakes it,
and waits until the queue is drained. While seeding (``strict``), a call with
nothing queued waits for its replies, so turns of different agents that run
at once (an agent asking another, a worker's hand-back) still take the
replies meant for them. Served live after seeding, an agent with nothing
queued answers with its canned reply.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from noeta.testing import ScriptedProvider, reply
from noeta.toolkit.empty_reply import EMPTY_REPLY_NUDGE

FALLBACK_REPLY = "好的。"
#: How long a strict call waits for its replies before the turn fails.
STRICT_WAIT = 60.0

AgentOf = Callable[[str], Awaitable[str]]


class ReplayModel(ScriptedProvider):
    def __init__(self) -> None:
        super().__init__()
        self._queue: deque[Any] = deque()
        self._agents: dict[str, deque[Any]] = {}
        self._queued = asyncio.Condition()
        self._agent_of: AgentOf | None = None
        self.strict = False
        self.canned: dict[str, str] = {}
        self.errors: list[str] = []

    def bind(self, agent_of: AgentOf | None) -> None:
        """How to tell which agent a call serves, from its root task id."""
        self._agent_of = agent_of

    def reset(self) -> None:
        """Drop every queued reply and recorded error."""
        self._queue.clear()
        self._agents.clear()
        self.errors.clear()

    def _target(self, agent: str | None) -> deque[Any]:
        return self._queue if agent is None else self._agents.setdefault(agent, deque())

    def say(self, *texts: str, agent: str | None = None) -> None:
        """Queue plain replies, one per model call ("" ends the turn silently)."""
        self._target(agent).extend(reply(text) for text in texts)
        self._wake()

    def call(
        self, tool: str, arguments: dict[str, Any], text: str = "", *, agent: str | None = None
    ) -> None:
        """Queue one model call that uses ``tool`` (the turn continues after it)."""
        self._target(agent).append(reply(text, (tool, arguments)))
        self._wake()

    def calls(
        self,
        calls: list[tuple[str, dict[str, Any]]],
        text: str = "",
        *,
        agent: str | None = None,
    ) -> None:
        """Queue one model call that uses several tools at once."""
        self._target(agent).append(reply(text, *calls))
        self._wake()

    def pending(self, agent: str | None = None) -> int:
        if agent is None:
            return len(self._queue) + sum(len(q) for q in self._agents.values())
        return len(self._agents.get(agent, ()))

    def _wake(self) -> None:
        async def notify() -> None:
            async with self._queued:
                self._queued.notify_all()

        try:
            asyncio.get_running_loop().create_task(notify())
        except RuntimeError:
            pass  # no loop yet: nobody can be waiting

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        if getattr(request, "output_schema", None):
            # Title side-calls: the shell shows the chat's own title anyway; a
            # new thing is named after the start of its message.
            return reply(json.dumps({"title": _side_title(request)}, ensure_ascii=False))
        self.requests.append(request)
        if _is_nudge(request):
            # A silent reply ("") is final: noeta asks once more; stay silent.
            return reply("")
        agent = await self._agent(request)
        response = await self._next(agent)
        if on_delta is not None and response.message.text:
            from noeta.core.types import Delta

            on_delta(Delta(kind="text", text=response.message.text))
        return response

    async def _agent(self, request: Any) -> str:
        root = getattr(request, "root_id", None)
        if self._agent_of is None or not root:
            return ""
        try:
            return await self._agent_of(str(root))
        except LookupError:
            return ""

    def _pop(self, agent: str) -> Any | None:
        own = self._agents.get(agent)
        if own:
            return own.popleft()
        if self._queue:
            return self._queue.popleft()
        return None

    async def _next(self, agent: str) -> Any:
        found = self._pop(agent)
        if found is not None or not self.strict:
            return found if found is not None else reply(self.canned.get(agent, FALLBACK_REPLY))
        try:
            async with asyncio.timeout(STRICT_WAIT):
                async with self._queued:
                    while (found := self._pop(agent)) is None:
                        await self._queued.wait()
        except TimeoutError:
            self.errors.append(f"{agent or 'a model call'} had no reply queued")
            raise
        return found


def _side_title(request: Any) -> str:
    text = "".join(m.text for m in getattr(request, "messages", None) or [])
    found = re.search(r"<message>\s*(.*?)\s*</message>", text, re.DOTALL)
    if not found:
        return "对话"
    line = next((part.strip() for part in found.group(1).splitlines() if part.strip()), "")
    return line[:12] or "对话"


def _is_nudge(request: Any) -> bool:
    messages = getattr(request, "messages", None) or []
    if not messages:
        return False
    return str(getattr(messages[-1], "text", "") or "").startswith(EMPTY_REPLY_NUDGE[:40])


MODEL = ReplayModel()
