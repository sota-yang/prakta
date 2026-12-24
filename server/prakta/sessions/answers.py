"""Which of the replies in a timeline are answers, and which only remarks on
the way.

What somebody asked opens a round; a Worker's report or a notice that wakes the
Bot goes on with it. A round's result is what the Bot said once all it had
handed out was back, with whatever later wakes added to that.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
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
#: ``Item.extra``: something came back and woke the Bot; the sub-agent or
#: command that ended with it, by its title.
WAKES, ENDED = "wakes", "ended"
#: ``Item.extra``: a Worker ended its run on this reply, whatever came after it.
FINAL = "final"


def at_length(text: str) -> bool:
    return len(text) >= LONG or bool(_LAID_OUT.search(text))


def only_keeps(item: Item, directories: Collection[Path]) -> bool:
    """Whether a tool card does nothing but hand over files, and read and write
    those in ``directories``."""
    calls = item.extra.get("whole") or ()
    roots = {path for each in directories for path in (each, each.resolve())}
    return bool(calls) and all(
        call["name"] == "hand_over"
        or (
            call["name"] in _FILE_TOOLS
            and any(
                Path(str(call["input"].get("file_path") or "")).is_relative_to(r) for r in roots
            )
        )
        for call in calls
    )


def mark_answers(items: Sequence[Item], *, is_note: Callable[[Item], bool], shown: bool) -> None:
    """Set ``RESULT`` and ``ROUND`` on the replies, and with ``shown`` the
    entry's ``answer``. ``is_note`` tells a tool card that only keeps notes."""
    awaited = _awaited(items)
    number = 0
    start = 0
    for index in range(len(items) + 1):
        if index < len(items) and not (items[index].extra.get(OPENS) and index > start):
            continue
        _mark_round(items[start:index], awaited[start:index], number, is_note, shown)
        number, start = number + 1, index


def _awaited(items: Sequence[Item]) -> list[bool]:
    """For each item, whether somebody the Bot gave work to is still at it.
    A command left running does not count: what is said meanwhile may be all."""
    others: set[str] = set()
    helpers: list[str] = []
    out = []
    for item in items:
        handoff = item.entry.get("handoff") or {}
        match handoff.get("direction"):
            case "spawn":
                others.add(str(handoff.get("child_session_id")))
            case "send":
                others.add(str(handoff.get("to_agent_id")))
            case "child_ended":
                others.discard(str(handoff.get("child_session_id")))
            case "inbox":
                others.discard(str(handoff.get("from_agent_id")))
        calls = zip(item.extra.get("whole") or (), item.entry.get("tools") or (), strict=False)
        for call, tool in calls:
            to = str(call["input"].get("id") or "")
            if tool.get("status") == "error":
                continue
            if call["name"] == "Agent":
                helpers.append(str(call["input"].get("description") or ""))
            elif call["name"] == "send_message" and to.startswith("w-"):
                others.add(to)
            elif call["name"] == "stop_work":
                others.discard(to)
        if item.extra.get(ENDED) in helpers:
            helpers.remove(item.extra[ENDED])
        out.append(bool(others or helpers))
    return out


def _mark_round(
    items: Sequence[Item],
    awaited: Sequence[bool],
    number: int,
    is_note: Callable[[Item], bool],
    shown: bool,
) -> None:
    turns = _last_words(items, is_note)
    # From the last turn back to the first one with nobody left at work.
    first = len(turns) - 1
    while first > 0 and not awaited[turns[first - 1][-1]]:
        first -= 1
    # What was said at length is more than "waiting for the tests" before it, and
    # more than "all done" after it when it did not wait for the last to be back.
    long = [i for i, turn in enumerate(turns) if any(_long(items[index]) for index in turn)]
    first = next((i for i in long if i >= first), long[-1] if long else first)
    result = {index for turn in turns[max(first, 0) :] for index in turn}
    read = result | {i for turn in turns if not awaited[turn[-1]] for i in turn}
    for index, item in enumerate(items):
        if not item.extra.get(REPLY):
            continue
        item.extra[ROUND] = number
        item.extra[RESULT] = index in result
        if shown:
            after = next((i for i in items[index + 1 :] if i.entry["kind"] != "thought"), None)
            asks = after is not None and after.entry["kind"] == "ask"
            item.entry["answer"] = index in read or asks or _long(item)


def _last_words(items: Sequence[Item], is_note: Callable[[Item], bool]) -> list[list[int]]:
    """The replies each turn of a round ended with: the last one, and those
    before it with nothing but notes between. A turn that went on working after
    its last reply has none."""
    turns: list[list[int]] = []
    words: list[int] = []
    for index, item in enumerate(items):
        if item.extra.get(WAKES):
            turns.append(words)
            words = []
        elif item.extra.get(FINAL):
            turns.append([index])
            words = []
        elif item.extra.get(REPLY):
            words.append(index)
        elif item.entry["kind"] in ("tool", "handoff") and not is_note(item):
            words = []
    return [turn for turn in (*turns, words) if turn]


def _long(item: Item) -> bool:
    return at_length(str(item.entry["text"]))
