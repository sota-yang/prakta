# ruff: noqa: RUF001
"""Watching the PRs of the listed repositories and reporting what changed.

The list call supplies the PR state used for transitions. ``updatedAt`` is
only an activity hint: comments/reviews are fetched for a baseline or for a
PR whose list-visible state changed, not for every unchanged PR each poll.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import prakta_sdk

from .gh import GhError, check_state, checks_summary, gh, parse_json

STATE_FILE = "pr-watch-state.json"
STATE_VERSION = 1
PR_LIST_FIELDS = (
    "number,title,url,headRefName,baseRefName,isDraft,reviewDecision,statusCheckRollup,updatedAt"
)
# gh's default page is 30; absent PRs are not treated as closed, but a larger
# page avoids silently watching only the first few PRs in an active repository.
PR_LIST_LIMIT = 1000


@dataclass(frozen=True, slots=True)
class WatchEvent:
    """One newly observed condition for a PR; ``kind`` is the declared event."""

    kind: str
    key: str
    fingerprint: str
    text: str


@dataclass(frozen=True, slots=True)
class Comment:
    """A non-empty issue comment or review body."""

    id: str
    fingerprint: str
    author: str
    body: str
    kind: str


def parse_repos(value: Any) -> list[str]:
    """Accept the manifest's newline/comma text as well as a real list."""
    if isinstance(value, list | tuple | set):
        items = [str(item) for item in value]
    else:
        items = str(value or "").replace(",", "\n").splitlines()
    return list(dict.fromkeys(item.strip() for item in items if item.strip()))


def setting_enabled(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def fingerprint(*parts: Any) -> str:
    """Stable fingerprint for an event identity or content."""
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]


def pr_key(repo: str, pr: dict[str, Any]) -> str:
    identity = pr.get("number")
    if identity is None:
        identity = pr.get("url") or fingerprint(pr.get("title"), pr.get("headRefName"))
    return f"{repo}#{identity}"


def failed_check_names(rollup: Any) -> list[str]:
    names: set[str] = set()
    for item in rollup or []:
        if not isinstance(item, dict) or check_state(item) != "failed":
            continue
        name = item.get("name") or item.get("context") or "unnamed check"
        names.add(str(name))
    return sorted(names)


def checks_status(rollup: Any) -> str:
    states = [check_state(item) for item in rollup or [] if isinstance(item, dict)]
    if "failed" in states:
        return "failed"
    if "running" in states:
        return "running"
    if states:
        return "passed"
    return ""


def pr_state_changed(
    pr: dict[str, Any], previous: dict[str, Any], *, since: str | None = None
) -> bool:
    """Whether a details fetch is warranted for an existing PR.

    ``since`` overrides the list-activity watermark for comment retries.
    """
    updated_at = previous.get("updated_at") if since is None else since
    return bool(
        (pr.get("updatedAt") and pr.get("updatedAt") != updated_at)
        or checks_status(pr.get("statusCheckRollup")) != previous.get("checks")
        or failed_check_names(pr.get("statusCheckRollup")) != previous.get("failed_checks")
        or str(pr.get("reviewDecision") or "") != previous.get("review_decision", "")
    )


def comments_needed(pr: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    if previous is None or not previous.get("comments_initialized"):
        return True
    if previous.get("comments_pending"):
        return True
    # ``comments_checked_at`` advances only after a successful details fetch;
    # a failed fetch is therefore retried on the next poll even if updatedAt
    # does not change again.
    return pr_state_changed(pr, previous, since=str(previous.get("comments_checked_at") or ""))


def _author(item: dict[str, Any]) -> str:
    author = item.get("author")
    if isinstance(author, dict):
        return str(author.get("login") or "unknown")
    return str(author or "unknown")


def _comment_body(item: dict[str, Any]) -> str:
    return " ".join(str(item.get("body") or "").split())


def extract_comments(details: dict[str, Any]) -> list[Comment]:
    """Extract issue comments and submitted review bodies with stable ids."""
    found: list[Comment] = []
    for kind, field in (("comment", "comments"), ("review", "reviews")):
        for item in details.get(field) or []:
            if not isinstance(item, dict) or item.get("viewerDidAuthor") is True:
                continue
            body = _comment_body(item)
            if not body:
                continue
            raw_id = item.get("id") or item.get("url")
            if not raw_id:
                raw_id = fingerprint(item.get("createdAt"), _author(item), body)
            comment_id = f"{kind}: {raw_id}"
            author = _author(item)
            review_state = str(item.get("state") or "").upper()
            content_fp = fingerprint(comment_id, author, review_state, body)
            found.append(
                Comment(
                    id=comment_id,
                    fingerprint=content_fp,
                    author=author,
                    body=body,
                    kind=f"{kind}: {review_state}" if review_state else kind,
                )
            )
    return found


def _comment_event(comment: Comment) -> WatchEvent:
    summary = comment.body if len(comment.body) <= 240 else comment.body[:237] + "..."
    label = "评审" if comment.kind.startswith("review") else "PR"
    return WatchEvent(
        kind="comment",
        key=comment.id,
        fingerprint=comment.fingerprint,
        text=f"{label} 有新评论，@{comment.author}：{summary}",
    )


def observe_pr(
    pr: dict[str, Any],
    previous: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    *,
    comments_requested: bool = False,
) -> tuple[list[WatchEvent], dict[str, Any]]:
    """Advance one PR's persistent state and return newly alertable events.

    ``previous is None`` is a baseline. ``details`` is the parsed comments and
    reviews payload; ``None`` means it was not fetched this round.
    """
    rollup = pr.get("statusCheckRollup")
    status = checks_status(rollup)
    failed = failed_check_names(rollup)
    decision = str(pr.get("reviewDecision") or "")
    old = previous if isinstance(previous, dict) else {}
    alerts = dict(old.get("alerts") or {})
    seen_comments = dict(old.get("seen_comments") or {})
    events: list[WatchEvent] = []

    if previous is not None:
        if status == "failed" and old.get("checks") != "failed":
            event_fp = fingerprint("checks", failed)
            summary = checks_summary(rollup)
            names = "、".join(failed) or "名字未知的检查"
            events.append(
                WatchEvent(
                    kind="checks_failed",
                    key="checks",
                    fingerprint=event_fp,
                    text=f"{summary}：{names}",
                )
            )
            alerts["checks"] = event_fp
        elif status != "failed":
            # Re-arm the same check event for a later failure episode.
            alerts.pop("checks", None)

        if decision == "CHANGES_REQUESTED" and old.get("review_decision") != decision:
            event_fp = fingerprint("review", decision)
            events.append(
                WatchEvent(
                    kind="changes_requested",
                    key="review_changes_requested",
                    fingerprint=event_fp,
                    text="评审要求修改",
                )
            )
            alerts["review_changes_requested"] = event_fp
        elif decision != "CHANGES_REQUESTED":
            alerts.pop("review_changes_requested", None)

    if details is not None:
        initialized = bool(old.get("comments_initialized"))
        for comment in extract_comments(details):
            is_new = comment.id not in seen_comments
            if previous is not None and initialized and is_new:
                key = f"comment: {comment.id}"
                if alerts.get(key) != comment.fingerprint:
                    events.append(_comment_event(comment))
                    alerts[key] = comment.fingerprint
            seen_comments[comment.id] = comment.fingerprint

    observed = {
        "number": pr.get("number"),
        "title": str(pr.get("title") or ""),
        "url": str(pr.get("url") or ""),
        "head_ref": str(pr.get("headRefName") or ""),
        "base_ref": str(pr.get("baseRefName") or ""),
        "updated_at": str(pr.get("updatedAt") or ""),
        "comments_checked_at": (
            str(pr.get("updatedAt") or "")
            if details is not None
            else str(old.get("comments_checked_at") or "")
        ),
        "comments_pending": (
            comments_requested and details is None
            if comments_requested
            else bool(old.get("comments_pending"))
        ),
        "checks": status,
        "failed_checks": failed,
        "review_decision": decision,
        "comments_initialized": bool(old.get("comments_initialized")) or details is not None,
        "seen_comments": seen_comments,
        "alerts": alerts,
    }
    return events, observed


def fresh_state() -> dict[str, Any]:
    return {"version": STATE_VERSION, "prs": {}, "reviews": None}


def load_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    prs = data.get("prs")
    reviews = data.get("reviews")
    return {
        "version": STATE_VERSION,
        "prs": prs if isinstance(prs, dict) else {},
        "reviews": reviews if isinstance(reviews, list) else None,
    }


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, sort_keys=True)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


async def _listed(ctx: prakta_sdk.PluginContext, args: list[str]) -> list[dict[str, Any]]:
    assert ctx.machine is not None
    found = parse_json(await gh(ctx.machine, args))
    if not isinstance(found, list) or any(not isinstance(item, dict) for item in found):
        raise ValueError(f"gh {args[0]} {args[1]} did not return a JSON list")
    return found


async def _details(ctx: prakta_sdk.PluginContext, url: str) -> dict[str, Any] | None:
    """The comments and reviews, or ``None`` to try again next time."""
    assert ctx.machine is not None
    try:
        parsed = parse_json(
            await gh(ctx.machine, ["pr", "view", url, "--json", "comments,reviews"])
        )
    except (GhError, ValueError) as exc:
        ctx.log.warning("pr_watch: the comments of %s could not be read: %s", url, exc)
        return None
    return parsed if isinstance(parsed, dict) else None


def _data(repo: str, pr: dict[str, Any]) -> dict[str, str]:
    return {
        "repo": repo,
        "pr": str(pr.get("url") or ""),
        "title": str(pr.get("title") or ""),
        "branch": str(pr.get("headRefName") or pr.get("head_ref") or ""),
    }


class PrWatch(prakta_sdk.Job):
    name = "pr_watch"
    title = "看 PR 有没有变化"
    default_schedule = "*/2 * * * *"

    async def run(self, ctx: prakta_sdk.PluginContext) -> None:
        repos = parse_repos(ctx.settings.get("repos"))
        if not repos:
            return
        if ctx.machine is None:
            raise RuntimeError("no machine is connected to run gh on")
        path = Path(ctx.data_dir or ".") / STATE_FILE
        try:
            state = load_state(path)
        except (OSError, ValueError) as exc:
            ctx.log.warning("pr_watch: ignoring unreadable state %s: %s", path, exc)
            state = fresh_state()
        failures: list[str] = []
        for repo in repos:
            try:
                await self._repo(ctx, repo, state)
            except (GhError, ValueError, OSError) as exc:
                failures.append(f"{repo}: {exc}")
        try:
            await self._review_requests(ctx, repos, state)
        except (GhError, ValueError, OSError) as exc:
            failures.append(str(exc))
        save_state(path, state)
        if failures:
            raise RuntimeError("; ".join(failures))

    async def _repo(self, ctx: prakta_sdk.PluginContext, repo: str, state: dict[str, Any]) -> None:
        listed = await _listed(
            ctx,
            ["pr", "list", "--repo", repo, "--state", "open", "--json", PR_LIST_FIELDS,
             "--limit", str(PR_LIST_LIMIT)],
        )  # fmt: skip
        with_comments = setting_enabled(ctx.settings.get("include_comments"))
        for pr in listed:
            key = pr_key(repo, pr)
            previous = state["prs"].get(key)
            previous = previous if isinstance(previous, dict) else None
            wanted = with_comments and comments_needed(pr, previous) and bool(pr.get("url"))
            details = await _details(ctx, str(pr["url"])) if wanted else None
            events, observed = observe_pr(pr, previous, details, comments_requested=wanted)
            for event in events:
                await ctx.emit(
                    event.kind,
                    key=f"{key}:{event.key}:{event.fingerprint}:{pr.get('updatedAt') or ''}",
                    text=f"{repo} #{pr.get('number')} {pr.get('title')}：{event.text}",
                    data=_data(repo, pr),
                )
            # Kept after the report: a crash in between repeats the key, not the loss.
            state["prs"][key] = observed
        await self._gone(ctx, repo, {pr_key(repo, pr) for pr in listed}, state)

    async def _gone(
        self, ctx: prakta_sdk.PluginContext, repo: str, open_keys: set[str], state: dict[str, Any]
    ) -> None:
        """PRs that left the open list: report the merged ones, forget all."""
        assert ctx.machine is not None
        for key in [k for k in state["prs"] if k.startswith(f"{repo}#") and k not in open_keys]:
            known = state["prs"][key]
            url = str(known.get("url") or "")
            if url:
                view = parse_json(await gh(ctx.machine, ["pr", "view", url, "--json", "state"]))
                if view.get("state") == "MERGED":
                    text = f"{repo} #{known.get('number')} {known.get('title')} 合并了"
                    await ctx.emit("merged", key=key, text=text, data=_data(repo, known))
            del state["prs"][key]

    async def _review_requests(
        self, ctx: prakta_sdk.PluginContext, repos: list[str], state: dict[str, Any]
    ) -> None:
        scope = [arg for repo in repos for arg in ("--repo", repo)]
        asked = await _listed(
            ctx,
            ["search", "prs", "--review-requested=@me", "--state=open", "--json",
             "number,title,url,repository", "--limit", "100", *scope],
        )  # fmt: skip
        before = state["reviews"]
        for pr in asked:
            url = str(pr.get("url") or "")
            if before is not None and url not in before:
                repo = str((pr.get("repository") or {}).get("nameWithOwner") or "")
                text = f"{repo} #{pr.get('number')} {pr.get('title')} 请你评审"
                await ctx.emit("review_requested", key=url, text=text, data=_data(repo, pr))
        state["reviews"] = [str(pr.get("url") or "") for pr in asked]


__all__ = [
    "Comment",
    "PrWatch",
    "WatchEvent",
    "checks_status",
    "comments_needed",
    "extract_comments",
    "failed_check_names",
    "fingerprint",
    "load_state",
    "observe_pr",
    "parse_repos",
    "pr_key",
    "save_state",
    "setting_enabled",
]
