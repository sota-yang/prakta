"""Gate turning an outsider conversation's write to a protected agent file
into a Prakta ask.

The file tools are the model-facing write path; shell writes to the data
dir are already fenced by the noeta sandbox in outsider conversations. A
protected write is refused here after staging the proposed content as an
ask; the owner's answer applies it through the agents block.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from noeta import Extension
from noeta.core.extension import Deny, Gate
from noeta.core.types import ToolUse

log = logging.getLogger("prakta.agents.file_gate")


class AgentFileChangeGate(Extension):
    """Intercepts Write/Edit calls targeting USER.md or another agent's
    SOUL.md in tasks the host marks as outsider conversations."""

    name = "prakta_agent_file_gate"

    def __init__(
        self,
        agents: Any,
        is_outsider: Callable[[Any], bool],
        agent_of: Callable[[Any], str],
        session_of_task: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self._agents = agents
        self._is_outsider = is_outsider
        self._agent_of = agent_of
        self._session_of_task = session_of_task

    async def before_tool(self, view: Any, call: ToolUse) -> Gate | None:
        if call.name not in ("Write", "Edit"):
            return None
        agent_id = self._agent_of(view.state)
        if not self._is_outsider(view.state):
            return None
        path = str(call.input.get("file_path") or "")
        protected = self._agents.protected_file_change(path, agent_id)
        if protected is None:
            return None
        content = await self._proposed_content(call, protected)
        if content is None:
            return Deny(reason=f"Could not stage the change to {protected}; re-read the file.")
        session_id = ""
        if self._session_of_task is not None:
            try:
                session_id = await self._session_of_task(view.state.root_id or view.task_id)
            except Exception:  # noqa: BLE001 -- attribution is best effort
                session_id = ""
        try:
            ask_id = await self._agents.request_agent_file_change(
                agent_id,
                protected,
                content,
                requested_by=agent_id,
                task_id=view.task_id,
                session_id=session_id,
            )
        except Exception as exc:
            log.exception("staging %s change for %s failed", protected, agent_id)
            return Deny(
                reason=f"The change to {protected} could not be queued for the owner: {exc}"
            )
        return Deny(
            reason=(
                f"Your edit to {protected} affects another agent and needs the owner's approval; "
                f"request {ask_id} was created. Do not write the file again; continue with work "
                "that does not require this change."
            )
        )

    async def _proposed_content(self, call: ToolUse, rel_path: str) -> str | None:
        if call.name == "Write":
            content = call.input.get("content")
            return content if isinstance(content, str) else None
        try:
            current = await self._agents.read_file(rel_path)
        except KeyError:
            return None
        old = str(call.input.get("old_string") or "")
        new = str(call.input.get("new_string") or "")
        if old not in current:
            return None
        if call.input.get("replace_all"):
            return current.replace(old, new)
        return current.replace(old, new, 1)
