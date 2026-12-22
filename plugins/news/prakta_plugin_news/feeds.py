"""Reading RSS 2.0, RSS 1.0 (RDF) and Atom feeds into plain items."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

ATOM = "{http://www.w3.org/2005/Atom}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RSS1 = "{http://purl.org/rss/1.0/}"
DC = "{http://purl.org/dc/elements/1.1/}"


def _text(value: str | None) -> str:
    """Feed text as one plain line: tags dropped, entities decoded."""
    if not value:
        return ""
    plain = html.unescape(re.sub(r"<[^>]+>", "", value))
    return " ".join(plain.split())


def _timestamp(value: str | None) -> float:
    if not value:
        return 0.0
    value = value.strip()
    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def _rss_items(items: list[ET.Element], ns: str = "") -> list[dict[str, Any]]:
    out = []
    for item in items:
        link = (item.findtext(f"{ns}link") or "").strip()
        if not link:
            guid = item.find("guid")
            if guid is not None and guid.get("isPermaLink", "true") != "false":
                link = (guid.text or "").strip()
        published = item.findtext("pubDate") or item.findtext(f"{DC}date")
        out.append(
            {
                "title": _text(item.findtext(f"{ns}title")),
                "link": link,
                "published": _timestamp(published),
            }
        )
    return out


def _atom_link(entry: ET.Element) -> str:
    for link in entry.findall(f"{ATOM}link"):
        if link.get("rel", "alternate") == "alternate" and link.get("href"):
            return str(link.get("href"))
    return ""


def parse_feed(content: bytes) -> tuple[str, list[dict[str, Any]]]:
    """The feed's title and its items (``title``, ``link``, ``published`` as a
    POSIX timestamp, 0 when unknown). ``ValueError`` when it is not a feed."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f"not XML: {exc}") from exc
    if root.tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise ValueError("an RSS feed without a channel")
        return _text(channel.findtext("title")), _rss_items(channel.findall("item"))
    if root.tag == f"{RDF}RDF":
        title = _text(root.findtext(f"{RSS1}channel/{RSS1}title"))
        return title, _rss_items(root.findall(f"{RSS1}item"), RSS1)
    if root.tag == f"{ATOM}feed":
        items = [
            {
                "title": _text(entry.findtext(f"{ATOM}title")),
                "link": _atom_link(entry),
                "published": _timestamp(
                    entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated")
                ),
            }
            for entry in root.findall(f"{ATOM}entry")
        ]
        return _text(root.findtext(f"{ATOM}title")), items
    raise ValueError(f"not an RSS or Atom feed (its root is {root.tag!r})")
