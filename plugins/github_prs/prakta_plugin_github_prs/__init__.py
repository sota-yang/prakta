# ruff: noqa: RUF001
"""GitHub through the ``gh`` CLI: the PRs waiting for you, the PR of a
branch, merging, re-running checks and commenting, and events when a PR
changes. ``gh`` runs on a Prakta machine (the main machine, or the branch's
own) with that machine's ``gh auth`` login."""

from __future__ import annotations

import asyncio
from typing import Any

import prakta_sdk

from .actions import comment, merge, rerun
from .gh import GhError, check_state, checks_summary, gh, parse_json
from .watch import PrWatch, checks_status, failed_check_names, parse_repos

SEARCH_FIELDS = "number,title,url,repository,isDraft,updatedAt"
VIEW_FIELDS = (
    "number,title,url,state,isDraft,headRefName,baseRefName,reviewDecision,statusCheckRollup"
)

_STATE_TEXT = {"OPEN": "开着", "MERGED": "合并了", "CLOSED": "关了"}
_REVIEW_TEXT = {
    "APPROVED": "通过了",
    "CHANGES_REQUESTED": "要改",
    "REVIEW_REQUIRED": "等评审",
}
_CHECK_TEXT = {"passed": "过了", "failed": "没过", "running": "在跑"}
_TONE: dict[str, prakta_sdk.Tone] = {"passed": "good", "failed": "bad", "running": "wait"}


def _repos(settings: dict[str, Any]) -> list[str]:
    return parse_repos(settings.get("repos"))


def _limit(settings: dict[str, Any]) -> int:
    value = settings.get("limit")
    return max(1, int(value)) if isinstance(value, (int, float)) else 10


async def pull_requests(
    ctx: prakta_sdk.PluginContext, target: prakta_sdk.ViewTarget
) -> prakta_sdk.Shape:
    """Open PRs that ask for your review, then your own open PRs that are not
    drafts, with how their checks stand."""
    machine = ctx.machine
    if machine is None:
        raise RuntimeError("no machine is connected to run gh on")
    limit = _limit(ctx.settings)
    scope = [arg for repo in _repos(ctx.settings) for arg in ("--repo", repo)]
    found: dict[str, tuple[dict[str, Any], str]] = {}
    searches = (("--review-requested=@me", "等你评审"), ("--author=@me", ""))
    search = ["search", "prs", "--state=open", "--json", SEARCH_FIELDS, "--limit", str(limit)]
    outputs = await asyncio.gather(
        *(gh(machine, [*search[:2], who, *search[2:], *scope]) for who, _ in searches)
    )
    for (_, why), output in zip(searches, outputs, strict=True):
        for pr in parse_json(output):
            if why == "" and pr.get("isDraft"):
                continue
            found.setdefault(str(pr.get("url")), (pr, why))
    picked = list(found.items())[:limit]
    views = await asyncio.gather(
        *(gh(machine, ["pr", "view", url, "--json", "statusCheckRollup,body"]) for url, _ in picked)
    )
    return prakta_sdk.Rows(
        rows=tuple(
            _row(url, pr, why, parse_json(raw))
            for (url, (pr, why)), raw in zip(picked, views, strict=True)
        )
    )


def _row(url: str, pr: dict[str, Any], why: str, view: dict[str, Any]) -> prakta_sdk.Row:
    rollup = view.get("statusCheckRollup")
    checks = checks_summary(rollup)
    failed = failed_check_names(rollup)
    about = str(view.get("body") or "").strip()
    return prakta_sdk.Row(
        text=f"#{pr.get('number')} {pr.get('title')}",
        sub="，".join(p for p in ((pr.get("repository") or {}).get("name") or "", why) if p),
        aside=checks,
        tone=_TONE.get(checks_status(rollup), ""),
        href=url,
        body="\n\n".join(p for p in (about, f"没过：{'、'.join(failed)}" if failed else "") if p),
        actions=_buttons(url, checks_status(rollup)),
    )


def _buttons(url: str, checks: str) -> tuple[prakta_sdk.Button, ...]:
    name = "rerun" if checks == "failed" else "merge"
    return (prakta_sdk.Button(action=name, input={"pr": url}),)


async def branch_pull_request(
    ctx: prakta_sdk.PluginContext, target: prakta_sdk.ViewTarget
) -> prakta_sdk.Shape:
    """The branch's PR: state, branches, review and each check."""
    if target.machine is None or not target.path:
        raise RuntimeError("the branch has no machine or worktree to run gh in")
    ref = target.branch or "HEAD"
    try:
        output = await gh(target.machine, ["pr", "view", ref, "--json", VIEW_FIELDS], target.path)
    except GhError as exc:
        if "no pull requests found" in exc.output.lower():
            return prakta_sdk.Facts(title="这个分支还没有 PR")
        raise
    pr = parse_json(output)
    url = str(pr.get("url") or "")
    is_open = pr.get("state") == "OPEN"
    state = "草稿" if pr.get("isDraft") else _STATE_TEXT.get(str(pr.get("state")), "")
    items = [
        prakta_sdk.Fact("状态", state, href=url),
        prakta_sdk.Fact("分支", f"{pr.get('headRefName')} → {pr.get('baseRefName')}"),
    ]
    review = _REVIEW_TEXT.get(str(pr.get("reviewDecision") or ""))
    if review:
        items.append(prakta_sdk.Fact("评审", review))
    rollup = pr.get("statusCheckRollup") or []
    for check in rollup:
        if isinstance(check, dict):
            result = check_state(check)
            items.append(
                prakta_sdk.Fact(
                    str(check.get("name") or check.get("context") or ""),
                    _CHECK_TEXT[result],
                    tone=_TONE[result],
                    href=str(check.get("detailsUrl") or check.get("targetUrl") or ""),
                )
            )
    return prakta_sdk.Facts(
        title=f"#{pr.get('number')} {pr.get('title')}",
        items=tuple(items),
        actions=_buttons(url, checks_status(rollup)) if is_open and not pr.get("isDraft") else (),
    )


__all__ = [
    "PrWatch",
    "branch_pull_request",
    "comment",
    "merge",
    "pull_requests",
    "rerun",
]
