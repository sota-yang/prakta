"""Reading pull requests through ``gh`` on a project's machine."""

from __future__ import annotations

import json
import re
from typing import Any

from prakta.machines import MachineHandle
from prakta_sdk import GitResult

#: Keep gh from prompting, colouring or checking for its own updates.
GH_ENV = {"GH_PROMPT_DISABLED": "1", "NO_COLOR": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
PR_FIELDS = "number,url,state,title,isDraft,statusCheckRollup"
_PR_URL = re.compile(r"/pull/(\d+)")


async def gh(handle: MachineHandle, cwd: str, *args: str, timeout: float = 60) -> GitResult:
    return await handle.run(["gh", *args], cwd=cwd, env=dict(GH_ENV), timeout=timeout)


async def view(handle: MachineHandle, cwd: str, ref: str) -> dict[str, Any] | None:
    """The pull request ``ref`` (number or head branch) as ``PullRequest``
    JSON; ``None`` when there is none or gh cannot read it."""
    viewed = await gh(handle, cwd, "pr", "view", ref, "--json", PR_FIELDS)
    if viewed.code != 0:
        return None
    try:
        data = _json(viewed.stdout)
    except ValueError:
        return None
    return pr_json(data) if isinstance(data, dict) and data.get("number") else None


def number_from_url(text: str) -> int | None:
    found = _PR_URL.search(text)
    return int(found.group(1)) if found else None


def pr_json(data: dict[str, Any]) -> dict[str, Any]:
    state = str(data.get("state") or "OPEN").lower()
    if state == "open" and data.get("isDraft"):
        state = "draft"
    checks = [_check_state(c) for c in data.get("statusCheckRollup") or [] if isinstance(c, dict)]
    return {
        "number": int(data["number"]),
        "url": str(data.get("url") or ""),
        "state": state if state in ("open", "draft", "merged", "closed") else "open",
        "title": str(data.get("title") or ""),
        "checks": _summary(checks),
        "checks_total": len(checks),
        "checks_failed": checks.count("failed"),
    }


def _summary(states: list[str]) -> str:
    if not states:
        return "unknown"
    if "failed" in states:
        return "failed"
    return "running" if "running" in states else "passed"


def _check_state(item: dict[str, Any]) -> str:
    """``passed``, ``failed`` or ``running`` for one check run or commit status."""
    if item.get("__typename") == "StatusContext" or "state" in item:
        state = str(item.get("state") or "").upper()
        if state == "SUCCESS":
            return "passed"
        return "running" if state in ("PENDING", "EXPECTED") else "failed"
    if str(item.get("status") or "").upper() != "COMPLETED":
        return "running"
    conclusion = str(item.get("conclusion") or "").upper()
    return "passed" if conclusion in ("SUCCESS", "NEUTRAL", "SKIPPED") else "failed"


def _json(output: str) -> Any:
    """The JSON gh printed, skipping warning lines before it."""
    try:
        return json.loads(output)
    except ValueError:
        start = output.find("{")
        if start < 0:
            raise
        return json.loads(output[start:])
