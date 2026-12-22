"""The news card: the newest items of the owner's RSS and Atom feeds.

Feeds are fetched with httpx at most once per ``refresh_minutes`` and cached
in the plugin's data dir, so the overview never waits on a feed it read
recently and a feed that is down still shows what it last had.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

import prakta_sdk

from .feeds import parse_feed

CACHE_FILE = "feeds.json"
#: A feed larger than this is refused rather than parsed.
MAX_FEED_BYTES = 2_000_000
FETCH_TIMEOUT = 10.0
USER_AGENT = "prakta-news/0.1"


def _number(settings: dict[str, Any], key: str, default: float) -> float:
    value = settings.get(key)
    return float(value) if isinstance(value, (int, float)) and value > 0 else default


def _sources(settings: dict[str, Any]) -> list[str]:
    text = str(settings.get("sources") or "")
    return list(dict.fromkeys(line.strip() for line in text.splitlines() if line.strip()))


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    feeds = data.get("feeds") if isinstance(data, dict) else None
    return feeds if isinstance(feeds, dict) else {}


def _save(path: Path, feeds: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"feeds": feeds}, handle, ensure_ascii=False)
    os.replace(tmp, path)


class NewsCard(prakta_sdk.Card):
    """ "Worth your time": the newest items across the configured feeds."""

    name = "news"
    title = "值得你看"
    icon = "doc"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.transport = transport
        self.clock = clock

    async def _fetch(self, client: httpx.AsyncClient, url: str) -> tuple[str, list[dict]]:
        response = await client.get(url)
        response.raise_for_status()
        if len(response.content) > MAX_FEED_BYTES:
            raise ValueError(f"the feed is larger than {MAX_FEED_BYTES} bytes")
        return parse_feed(response.content)

    async def data(self, ctx: prakta_sdk.PluginContext) -> prakta_sdk.Shape:
        sources = _sources(ctx.settings)
        if not sources:
            return prakta_sdk.Rows()
        cache_path = Path(ctx.data_dir or ".") / CACHE_FILE
        feeds = _load(cache_path)
        now = self.clock()
        refresh = _number(ctx.settings, "refresh_minutes", 60) * 60
        due = [
            url
            for url in sources
            if url not in feeds or now - float(feeds[url].get("checked_at") or 0) >= refresh
        ]
        if due:
            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=FETCH_TIMEOUT,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                results = await asyncio.gather(
                    *(self._fetch(client, url) for url in due), return_exceptions=True
                )
            for url, result in zip(due, results, strict=True):
                entry: dict[str, Any] = dict(feeds.get(url) or {"title": "", "items": []})
                entry["checked_at"] = now
                if isinstance(result, BaseException):
                    entry["error"] = f"{type(result).__name__}: {result}"
                    ctx.log.warning("feed %s could not be read: %s", url, entry["error"])
                else:
                    entry.update(title=result[0], items=result[1], fetched_at=now, error="")
                feeds[url] = entry
            _save(cache_path, feeds)
        return prakta_sdk.Rows(
            rows=self._rows(feeds, sources, int(_number(ctx.settings, "limit", 5)))
        )

    def _rows(
        self, feeds: dict[str, Any], sources: list[str], limit: int
    ) -> tuple[prakta_sdk.Row, ...]:
        items = []
        for url in sources:
            feed = feeds.get(url) or {}
            for item in feed.get("items") or []:
                if item.get("title"):
                    items.append((float(item.get("published") or 0), feed.get("title") or "", item))
        items.sort(key=lambda entry: entry[0], reverse=True)
        rows: list[prakta_sdk.Row] = []
        seen: set[str] = set()
        for _, feed_title, item in items:
            key = item.get("link") or item["title"]
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                prakta_sdk.Row(text=item["title"], sub=feed_title, href=item.get("link") or "")
            )
            if len(rows) >= limit:
                break
        return tuple(rows)


__all__ = ["NewsCard"]
