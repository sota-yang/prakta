"""The news view against RSS and Atom fixtures served by a mock transport."""

# ruff: noqa: RUF001  # the fixtures' Chinese titles use full-width punctuation

from __future__ import annotations

import json
import time
from collections.abc import Callable
from functools import partial
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import Any

import httpx
import jsonschema
from referencing import Registry, Resource

import prakta_sdk
from prakta_plugin_news import check, news

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
MANIFEST = HERE.parent / ".noeta-plugin" / "plugin.json"
EVENTS = json.loads((HERE.parents[2] / "schemas" / "events.schema.json").read_text())
SHAPE = jsonschema.Draft202012Validator(
    {"$ref": f"{EVENTS['$id']}#/$defs/Shape"},
    registry=Registry().with_resource(EVENTS["$id"], Resource.from_contents(EVENTS)),
)
RSS_URL = "https://news.example.com/rss"
TARGET = prakta_sdk.ViewTarget(place="home")
ATOM_URL = "https://releases.example.com/atom"


class Feeds:
    """Serves the fixtures and counts requests; ``down`` makes a URL fail."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.down: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        assert request.headers["user-agent"].startswith("prakta-news/")
        if url in self.down:
            return httpx.Response(503)
        if url == RSS_URL:
            return httpx.Response(200, content=(FIXTURES / "rss.xml").read_bytes())
        if url == ATOM_URL:
            return httpx.Response(200, content=(FIXTURES / "atom.xml").read_bytes())
        return httpx.Response(200, content=b"<html><body>not a feed</body></html>")


def context(tmp_path: Path, **settings: object) -> prakta_sdk.PluginContext:
    values = {"sources": [RSS_URL, ATOM_URL], "limit": 4, "refresh_minutes": 60}
    values.update(settings)
    return prakta_sdk.PluginContext(name="news", settings=values, data_dir=str(tmp_path))


def reader(feeds: Feeds, clock: Callable[[], float] = time.time) -> Any:
    return partial(news, target=TARGET, transport=httpx.MockTransport(feeds.handler), clock=clock)


async def test_news_merges_feeds_newest_first(tmp_path: Path) -> None:
    feeds = Feeds()
    read = partial(
        news, target=TARGET, transport=httpx.MockTransport(feeds.handler), clock=lambda: 1_000.0
    )

    shape = await read(context(tmp_path))

    assert isinstance(shape, prakta_sdk.Rows)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert [(r.text, r.sub, r.href) for r in shape.rows] == [
        (
            "Claude Code 新版的 hooks 改了字段名",
            "Claude Code releases",
            "https://releases.example.com/claude-code/2.9",
        ),
        (
            "noeta 上了 HN 首页，评论在问 Postgres 多 worker",
            "Hacker News: noeta",
            "https://news.example.com/item?id=1",
        ),
        (
            "一个中转站被封的讨论，和 relaydesk 的做法有关",
            "Hacker News: noeta",
            "https://news.example.com/item?id=2",
        ),
        (
            "Codex app-server 加了 thread 导出",
            "Claude Code releases",
            "https://releases.example.com/codex/0.80",
        ),
    ]
    more = await news(
        context(tmp_path, limit=10, refresh_minutes=0.0001),
        TARGET,
        transport=httpx.MockTransport(feeds.handler),
    )
    assert isinstance(more, prakta_sdk.Rows)
    assert more.rows[-1].text == "An item & its escaped markup"


async def test_feeds_are_cached_in_the_data_dir_until_refresh(tmp_path: Path) -> None:
    feeds = Feeds()
    now = [1_000.0]
    read = partial(
        news, target=TARGET, transport=httpx.MockTransport(feeds.handler), clock=lambda: now[0]
    )

    await read(context(tmp_path))
    assert sorted(feeds.requests) == sorted([ATOM_URL, RSS_URL])
    cached = json.loads((tmp_path / "feeds.json").read_text())["feeds"]
    assert cached[RSS_URL]["title"] == "Hacker News: noeta"

    now[0] += 59 * 60
    await read(context(tmp_path))
    assert len(feeds.requests) == 2

    now[0] += 2 * 60
    await news(
        context(tmp_path),
        TARGET,
        transport=httpx.MockTransport(feeds.handler),
        clock=lambda: now[0],
    )
    assert len(feeds.requests) == 4


async def test_a_feed_that_is_down_keeps_what_it_last_had(tmp_path: Path) -> None:
    feeds = Feeds()
    now = [1_000.0]
    read = partial(
        news, target=TARGET, transport=httpx.MockTransport(feeds.handler), clock=lambda: now[0]
    )
    await read(context(tmp_path))

    feeds.down.add(RSS_URL)
    now[0] += 3600
    shape = await read(context(tmp_path))

    assert isinstance(shape, prakta_sdk.Rows)
    assert "Hacker News: noeta" in {r.sub for r in shape.rows}
    cached = json.loads((tmp_path / "feeds.json").read_text())["feeds"]
    assert cached[RSS_URL]["error"].startswith("HTTPStatusError")
    assert cached[ATOM_URL]["error"] == ""


async def test_no_sources_or_a_page_that_is_not_a_feed(tmp_path: Path) -> None:
    feeds = Feeds()
    read = reader(feeds)
    assert await read(context(tmp_path, sources=[])) == prakta_sdk.Rows()
    assert feeds.requests == []

    shape = await read(context(tmp_path, sources=["https://example.com/page"]))
    assert shape == prakta_sdk.Rows()
    cached = json.loads((tmp_path / "feeds.json").read_text())["feeds"]
    assert cached["https://example.com/page"]["error"] == (
        "ValueError: not an RSS or Atom feed (its root is 'html')"
    )


def test_entry_point_and_manifest() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_PLUGINS, name="news")
    assert entry.load().news is news
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "news"
    assert manifest["version"] == version("prakta-plugin-news")
    assert manifest["api"] == prakta_sdk.API


async def test_check_wants_one_feed_that_can_be_read(tmp_path: Path) -> None:
    feeds = Feeds()
    transport = httpx.MockTransport(feeds.handler)
    both = await check(context(tmp_path), transport=transport)
    assert both == prakta_sdk.Check(True, "订阅源 2 个可用")

    private = "https://page.example.com/feed?key=s3cret"
    some = await check(context(tmp_path, sources=[RSS_URL, private]), transport=transport)
    assert some.ok and "https://page.example.com/feed" in some.text and "s3cret" not in some.text

    feeds.down = {RSS_URL, ATOM_URL}
    none = await check(context(tmp_path), transport=transport)
    assert not none.ok and "无法读取" in none.text
    empty = await check(context(tmp_path, sources=[]), transport=transport)
    assert not empty.ok and "没有订阅源" in empty.text
    assert not list(tmp_path.iterdir())
