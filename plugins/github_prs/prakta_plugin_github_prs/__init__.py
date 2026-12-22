"""GitHub through the ``gh`` CLI: an overview card of the PRs waiting for
you and a PR panel for a branch. ``gh`` runs on a Prakta machine (the main
machine for the card, the branch's machine for the panel), using that
machine's own ``gh auth`` login."""

from __future__ import annotations

import asyncio
from typing import Any

import prakta_sdk

from .gh import GhError, check_state, checks_summary, gh, parse_json
from .watch import PrWatch, parse_repos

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


def _repos(settings: dict[str, Any]) -> list[str]:
    return parse_repos(settings.get("repos"))


def _limit(settings: dict[str, Any]) -> int:
    value = settings.get("limit")
    return max(1, int(value)) if isinstance(value, (int, float)) else 10


class PullRequestsCard(prakta_sdk.Card):
    """ "PRs waiting for you": open PRs that ask for your review, then your
    own open PRs that are not drafts, with how their checks stand."""

    name = "pr"
    title = "等你看的 PR"
    icon = "gh"

    async def data(self, ctx: prakta_sdk.PluginContext) -> prakta_sdk.Shape:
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
            *(gh(machine, ["pr", "view", url, "--json", "statusCheckRollup"]) for url, _ in picked)
        )
        rows = []
        for (url, (pr, why)), raw in zip(picked, views, strict=True):
            view = parse_json(raw)
            repo = (pr.get("repository") or {}).get("name") or ""
            checks = checks_summary(view.get("statusCheckRollup"))
            rows.append(
                prakta_sdk.Row(
                    text=f"#{pr.get('number')} {pr.get('title')}",
                    sub=why,
                    aside="　".join(part for part in (repo, checks) if part),
                    href=url,
                )
            )
        return prakta_sdk.Rows(rows=tuple(rows))


class PullRequestPanel(prakta_sdk.Panel):
    """The branch's PR: state, branches, review and each check."""

    name = "pr"
    title = "PR"
    icon = "gh"
    applies_to = "branch"

    async def data(
        self, ctx: prakta_sdk.PluginContext, target: prakta_sdk.PanelTarget
    ) -> prakta_sdk.Shape:
        if target.machine is None or not target.path:
            raise RuntimeError("the branch has no machine or worktree to run gh in")
        ref = target.branch or "HEAD"
        try:
            output = await gh(
                target.machine, ["pr", "view", ref, "--json", VIEW_FIELDS], target.path
            )
        except GhError as exc:
            if "no pull requests found" in exc.output.lower():
                return prakta_sdk.Rows(title="这个分支还没有 PR")
            raise
        pr = parse_json(output)
        state = "草稿" if pr.get("isDraft") else _STATE_TEXT.get(str(pr.get("state")), "")
        rows = [
            prakta_sdk.Row(text="状态", aside=state, href=str(pr.get("url") or "")),
            prakta_sdk.Row(text=f"{pr.get('headRefName')} → {pr.get('baseRefName')}"),
        ]
        review = _REVIEW_TEXT.get(str(pr.get("reviewDecision") or ""))
        if review:
            rows.append(prakta_sdk.Row(text="评审", aside=review))
        for check in pr.get("statusCheckRollup") or []:
            if isinstance(check, dict):
                name = check.get("name") or check.get("context") or ""
                rows.append(
                    prakta_sdk.Row(
                        text=str(name),
                        sub=str(check.get("workflowName") or ""),
                        aside=_CHECK_TEXT[check_state(check)],
                        href=str(check.get("detailsUrl") or check.get("targetUrl") or ""),
                    )
                )
        return prakta_sdk.Rows(title=f"#{pr.get('number')} {pr.get('title')}", rows=tuple(rows))


__all__ = ["PrWatch", "PullRequestPanel", "PullRequestsCard"]
