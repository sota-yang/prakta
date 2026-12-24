"""Which of the replies in a timeline are answers, and which only remarks on
the way.

What somebody asked opens a round; a Worker's report or a notice that wakes the
Bot goes on with it. A round's result is what was said last, together with what
came before it when nothing but housekeeping lies between.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .normalize import Item

#: From here on a reply was written to be read, whatever follows it.
LONG = 400
_LAID_OUT = re.compile(r"^(#{1,6}\s+\S|\|.*\|\s*$)", re.M)

_FILE_TOOLS = ("Read", "Write", "Edit", "MultiEdit")

#: ``Item.extra``: it opens a round, it is a reply, a reply that belongs to its
#: round's result, and the number of its round.
OPENS, REPLY, RESULT, ROUND = "opens", "reply", "result", "round"
#: ``Item.extra``: something came back and woke the Bot.
WAKES = "wakes"


def at_length(text: str) -> bool:
    return len(text) >= LONG or bool(_LAID_OUT.search(text))


def only_touches(item: Item, directory: Path) -> bool:
    """Whether a tool card does nothing but read and write files in ``directory``."""
    calls = item.extra.get("whole") or ()
    roots = {directory, directory.resolve()}
    return bool(calls) and all(
        call["name"] in _FILE_TOOLS
        and any(Path(str(call["input"].get("file_path") or "")).is_relative_to(r) for r in roots)
        for call in calls
    )


def mark_answers(items: Sequence[Item], *, is_note: Callable[[Item], bool], shown: bool) -> None:
    """Set ``RESULT`` and ``ROUND`` on the replies, and with ``shown`` the
    entry's ``answer``. ``is_note`` tells a tool card that only keeps notes."""
    number = 0
    start = 0
    for index in range(len(items) + 1):
        if index < len(items) and not (items[index].extra.get(OPENS) and index > start):
            continue
        _mark_round(items[start:index], number, is_note, shown)
        number, start = number + 1, index


def _mark_round(
    items: Sequence[Item], number: int, is_note: Callable[[Item], bool], shown: bool
) -> None:
    replies = [i for i, item in enumerate(items) if item.extra.get(REPLY)]
    result: set[int] = set()
    until = len(items)
    for index in reversed(replies):
        text = str(items[index].entry["text"])
        between = [i for i in items[index + 1 : until] if _is_work(i) and not is_note(i)]
        woken = bool(between) and all(i.extra.get(WAKES) for i in between)
        if between and not (woken and result and at_length(text)):
            break
        result.add(index)
        until = index
    for index in replies:
        item = items[index]
        item.extra[ROUND] = number
        item.extra[RESULT] = index in result
        if shown:
            after = next((i for i in items[index + 1 :] if i.entry["kind"] != "thought"), None)
            asks = after is not None and after.entry["kind"] == "ask"
            item.entry["answer"] = index in result or asks or at_length(str(item.entry["text"]))


def _is_work(item: Item) -> bool:
    return item.entry["kind"] in ("tool", "handoff") or bool(item.extra.get(WAKES))
