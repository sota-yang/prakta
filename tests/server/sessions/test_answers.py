"""Which replies are answers, and a round's result."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from prakta.sessions.answers import (
    LONG,
    OPENS,
    REPLY,
    RESULT,
    ROUND,
    WAKES,
    mark_answers,
    only_touches,
)
from prakta.sessions.normalize import Item

MEMORY = Path("/data/agents/main/memory")
REPORT = "# 结论\n\n" + "写得不错。" * 20


def item(kind: str, text: str = "", **extra: Any) -> Item:
    return Item({"kind": kind, "text": text}, datetime.now(UTC), extra=extra)


def asked(text: str = "看一下") -> Item:
    return item("message", text, **{OPENS: True})


def said(text: str) -> Item:
    return item("message", text, **{REPLY: True})


def back(text: str = "Worker 已完成") -> Item:
    return item("handoff", text, **{WAKES: True})


def tool(name: str = "Bash", **arg: Any) -> Item:
    return item("tool", whole=[{"name": name, "input": arg}])


def noted() -> Item:
    return tool("Write", file_path=str(MEMORY / "a.md"))


def marked(*items: Item) -> dict[str, tuple[bool, bool]]:
    """Each reply's text with whether it is of the result, and an answer."""
    mark_answers(items, is_note=lambda i: only_touches(i, MEMORY), shown=True)
    return {
        i.entry["text"]: (i.extra[RESULT], i.entry["answer"]) for i in items if i.extra.get(REPLY)
    }


def test_the_last_words_are_the_result_and_a_remark_is_not() -> None:
    assert marked(asked(), said("先看代码"), tool(), said("改好了")) == {
        "先看代码": (False, False),
        "改好了": (True, True),
    }


def test_a_report_stays_the_result_when_only_memory_follows() -> None:
    assert marked(asked(), tool(), said(REPORT), noted(), said("已记下")) == {
        REPORT: (True, True),
        "已记下": (True, True),
    }
    # Any other work after it makes what follows the result; at length it is still read.
    later = marked(asked(), said(REPORT), noted(), tool(), said("改好了"))
    assert later == {REPORT: (False, True), "改好了": (True, True)}


def test_a_late_report_does_not_displace_what_was_said_at_length() -> None:
    assert marked(asked(), back(), said(REPORT), back(), said("都结束了"))[REPORT] == (True, True)
    assert marked(asked(), said("在等两个"), back(), said("都好"))["在等两个"] == (False, False)


def test_a_question_takes_what_was_said_before_it_along() -> None:
    assert marked(asked(), said("有两种做法。"), item("ask"), asked("第一种"), said("好")) == {
        "有两种做法。": (True, True),
        "好": (True, True),
    }
    assert marked(asked(), said("有两种。"), item("ask"), tool(), said("好"))["有两种。"] == (
        False,
        True,
    )


def test_each_question_opens_a_round() -> None:
    items = [asked(), said("一"), asked("再来"), said("二"), back(), said("三")]
    assert marked(*items)["一"] == (True, True)
    assert [i.extra[ROUND] for i in items if i.extra.get(REPLY)] == [0, 1, 1]


def test_what_was_sent_to_somebody_is_not_judged() -> None:
    items = [asked(), said("在看"), tool(), said("好了")]
    mark_answers(items, is_note=lambda _: False, shown=False)
    assert not any("answer" in i.entry for i in items)


def test_at_length_or_laid_out() -> None:
    long = "字" * LONG
    for text in (long, "| a | b |\n|---|---|", "## 结论\n好"):
        assert marked(asked(), said(text), tool(), said("好了"))[text] == (False, True)


def test_only_files_of_the_memory_are_notes() -> None:
    assert only_touches(noted(), MEMORY)
    assert not only_touches(tool("Write", file_path="/data/agents/main/memory-of/a.md"), MEMORY)
    assert not only_touches(tool("Bash", command=f"cat {MEMORY}/a.md"), MEMORY)
    assert not only_touches(tool("Write", file_path=""), MEMORY)
    assert not only_touches(item("tool"), MEMORY)
