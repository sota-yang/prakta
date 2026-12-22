"""The daily memory tidy: one message asking the assistant to add to
``USER.md`` what is worth keeping from the past day's conversations.

The job only sends the message, into a conversation of its own that holds
none of the day's talk: the prompt has the assistant read the day's
conversations with the ``prakta conversations`` command (the built-in
``prakta-conversations`` skill). The assistant edits ``USER.md`` in its own
turn, so the change is the agent's (committed and revertible like any of its
edits) and goes through the same permissions.
"""

from __future__ import annotations

from typing import Any

import prakta_sdk


class MemoryTidy(prakta_sdk.Job):
    name = "tidy"
    title = "整理记忆"
    default_schedule = "0 4 * * *"

    async def run(self, ctx: Any) -> None:
        prompt = str(ctx.settings.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("the prompt setting is empty")
        await ctx.message_agent(prompt)


__all__ = ["MemoryTidy"]
