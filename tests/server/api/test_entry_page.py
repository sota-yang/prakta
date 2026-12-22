"""Timeline paging: the web shell loads the newest page, then walks `prev_cursor` back."""

from __future__ import annotations

import pkgutil

entry_page = pkgutil.resolve_name("prakta.api.sessions_routes.entry_page")


def _timeline(n: int) -> list[dict[str, int]]:
    return [{"seq": i} for i in range(1, n + 1)]


def test_newest_page_points_at_older_entries() -> None:
    page = entry_page(_timeline(250), after=None, before=None, limit=200)
    assert [e["seq"] for e in page["items"]] == list(range(51, 251))
    assert page["prev_cursor"] == "51"
    assert page["next_cursor"] is None


def test_walking_prev_cursor_reaches_the_first_entry() -> None:
    entries = _timeline(250)
    page = entry_page(entries, after=None, before=51, limit=200)
    assert [e["seq"] for e in page["items"]] == list(range(1, 51))
    assert page["prev_cursor"] is None
    assert page["next_cursor"] == "50"


def test_short_timeline_has_no_older_page() -> None:
    page = entry_page(_timeline(7), after=None, before=None, limit=200)
    assert len(page["items"]) == 7
    assert page["prev_cursor"] is None and page["next_cursor"] is None
