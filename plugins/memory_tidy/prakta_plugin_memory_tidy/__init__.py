"""The daily memory tidy: a message to each Bot asking it to sort what it
remembers, and to the main Bot to add to ``USER.md`` what the past day's
conversations showed about the owner.

The job only sends messages, into conversations of their own that hold none
of the day's talk: the main Bot reads the day's conversations with the
``prakta conversations`` command (the built-in ``prakta-conversations``
skill). A Bot edits its files in its own turn, so the change is the Bot's
(committed and revertible like any of its edits) and goes through the same
permissions.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import prakta_sdk

#: When each Bot was last asked to tidy its memories, in epoch seconds.
TIDIED = "tidied.json"


class MemoryTidy(prakta_sdk.Job):
    name = "tidy"
    title = "整理记忆"
    default_schedule = "0 4 * * *"

    async def run(self, ctx: Any) -> None:
        day, memories = (
            str(ctx.settings.get(key) or "").strip() for key in ("prompt", "memory_prompt")
        )
        if not day and not memories:
            raise ValueError("both prompt settings are empty")
        record = Path(ctx.data_dir) / TIDIED
        tidied = _tidied(record)
        for bot in await ctx.bots():
            # Its own tidying changes its memories too, so a Bot is asked once
            # more on the next day and then left alone until something is new.
            changed = bot.memories > 1 and bot.memories_changed_at > tidied.get(bot.id, 0.0)
            parts = [day if bot.main else "", memories if changed else ""]
            text = "\n\n".join(part for part in parts if part)
            if not text:
                continue
            await ctx.message_agent(text, bot.id)
            if changed and memories:
                tidied[bot.id] = time.time()
                record.write_text(json.dumps(tidied), encoding="utf-8")


async def check(ctx: prakta_sdk.PluginContext) -> prakta_sdk.Check:
    """Always: it needs nothing but the Bots."""
    return prakta_sdk.Check(True)


def _tidied(record: Path) -> dict[str, float]:
    try:
        return dict(json.loads(record.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


__all__ = ["MemoryTidy", "check"]
