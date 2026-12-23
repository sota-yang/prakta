# ruff: noqa: RUF001
"""What can be done to a PR, through ``gh`` with the machine's own login."""

from __future__ import annotations

import re
from typing import Any

import prakta_sdk

from .gh import check_state, gh, parse_json

_REFERENCE = re.compile(r"^(?:https://github\.com/)?([\w.-]+/[\w.-]+?)(?:/pull/|#)(\d+)/?$")
_RUN = re.compile(r"/actions/runs/(\d+)")


def _machine(ctx: prakta_sdk.PluginContext) -> prakta_sdk.Machine:
    if ctx.machine is None:
        raise RuntimeError("没有连上能运行 gh 的机器")
    return ctx.machine


def reference(value: Any) -> tuple[str, str]:
    """``owner/repo#12`` or a PR's address as (repo, number)."""
    found = _REFERENCE.match(str(value or "").strip())
    if found is None:
        raise ValueError(f"{value!r} 不是 PR 的地址，也不是 owner/repo#编号")
    return found[1], found[2]


async def merge(ctx: prakta_sdk.PluginContext, input: dict[str, Any]) -> str:
    repo, number = reference(input["pr"])
    how = str(ctx.settings.get("merge_method") or "merge")
    await gh(_machine(ctx), ["pr", "merge", number, "--repo", repo, f"--{how}"])
    return f"已合并 {repo}#{number}"


async def rerun(ctx: prakta_sdk.PluginContext, input: dict[str, Any]) -> str:
    repo, number = reference(input["pr"])
    machine = _machine(ctx)
    view = parse_json(
        await gh(machine, ["pr", "view", number, "--repo", repo, "--json", "statusCheckRollup"])
    )
    runs = {
        found[1]
        for check in view.get("statusCheckRollup") or []
        if check_state(check) == "failed"
        and (found := _RUN.search(str(check.get("detailsUrl") or "")))
    }
    if not runs:
        return f"{repo}#{number} 没有能重跑的检查"
    for run in sorted(runs):
        await gh(machine, ["run", "rerun", run, "--failed", "--repo", repo])
    return f"已重跑 {repo}#{number} 没过的检查"


async def comment(ctx: prakta_sdk.PluginContext, input: dict[str, Any]) -> str:
    repo, number = reference(input["pr"])
    await gh(_machine(ctx), ["pr", "comment", number, "--repo", repo, "--body", str(input["text"])])
    return f"已评论 {repo}#{number}"
