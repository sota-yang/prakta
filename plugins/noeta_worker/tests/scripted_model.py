"""An offline model for the real noeta CLI, registered by the tests as the
``prakta_test_scripted`` provider (entry-point group ``noeta.providers``).

The script is the JSON file named by ``PRAKTA_SCRIPT``: ``{"steps": [...]}``
with steps ``{"text": str, "calls": [{"name", "input"}], "sleep": s}``. The
step answered is the number of assistant messages already in the
conversation, so a reply depends only on the conversation (each CLI process
and each resume starts fresh).
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from noeta.testing import ScriptedProvider, reply


class FileScriptedProvider(ScriptedProvider):
    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        with open(os.environ["PRAKTA_SCRIPT"], encoding="utf-8") as handle:
            steps = json.load(handle)["steps"]
        index = sum(1 for m in request.messages if m.role == "assistant")
        step: dict[str, Any] = (
            steps[index] if index < len(steps) else {"text": f"(no step {index})"}
        )
        if step.get("sleep"):
            await asyncio.sleep(float(step["sleep"]))
        raw: list[dict[str, Any]] = step.get("calls") or []
        calls: list[tuple[str, dict[str, Any]]] = [(c["name"], c["input"]) for c in raw]
        self.steps = [reply(step.get("text", ""), *calls)]
        return await super().complete(request, on_delta)


def provider(**_kw: Any) -> FileScriptedProvider:
    return FileScriptedProvider()
