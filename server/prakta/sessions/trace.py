"""What a conversation did, step by step (the shell's "执行过程" page).

The unit is the model call: a step with its length and size, and under it the
tools it called. A Worker stands under the call that started it, with steps of
its own. What people, Bots and Workers said, asks and notes come from the
conversation's entries, so this page and the conversation word them alike.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from prakta.noeta_host import TaskEvent
from prakta.routing import without_places
from prakta.usage import SessionTokens

from .answers import REPLY
from .normalize import (
    ASK_OWNER_TOOL,
    ASK_TOOL,
    Item,
    as_dict,
    main_arg,
    moment,
    text_of,
    thoughts_of,
)

Kind = Literal["message", "model", "tool", "worker", "thought", "ask", "output", "summary", "note"]
State = Literal["running", "done", "failed"]

#: How much of a step's text its row carries.
LINE_CHARS = 240
_WORKER_STATES: dict[str, State] = {
    **dict.fromkeys(("running", "waiting"), "running"),
    **dict.fromkeys(("failed", "interrupted"), "failed"),
}
#: Waiting for a person is no work.
_WAITS = (ASK_TOOL, ASK_OWNER_TOOL)
_NO_REPLY = "没有收到回复"
_NO_RESULT = "没有执行完"


@dataclass(slots=True)
class Step:
    """One row. ``text``, ``input``, ``output`` and ``thoughts`` are whole;
    :meth:`row` cuts them to a line."""

    id: str
    kind: Kind
    at: datetime
    parent: str | None = None
    name: str = ""
    actor: dict[str, Any] | None = None
    state: State = "done"
    ended: datetime | None = None
    #: The times it was at work, where that is not from ``at`` to ``ended``: a
    #: Worker told to go on rested in between.
    runs: list[tuple[datetime, datetime | None]] | None = None
    tokens: SessionTokens | None = None
    #: The session it is about: a Worker's own page.
    session_id: str | None = None
    text: str = ""
    input: dict[str, Any] | None = None
    output: str | None = None
    thoughts: str | None = None

    def end(self, at: datetime, state: State, text: str | None = None) -> None:
        self.ended, self.state = at, state
        if text is not None:
            self.text = text

    @property
    def seconds(self) -> float | None:
        if not self.ended:
            return None
        spans = self.runs or [(self.at, self.ended)]
        return sum((end - start).total_seconds() for start, end in spans if end)

    def row(self) -> dict[str, Any]:
        line = " ".join(self.text.split())
        return {
            "id": self.id,
            "parent": self.parent,
            "kind": self.kind,
            "at": self.at.isoformat(),
            "seconds": self.seconds,
            "state": self.state,
            "name": self.name,
            "actor": self.actor,
            "text": line if len(line) <= LINE_CHARS else line[: LINE_CHARS - 1] + "…",
            "tokens": self.tokens.as_dict() if self.tokens else None,
            "session_id": self.session_id,
        }

    def whole(self) -> dict[str, Any]:
        return {
            **self.row(),
            "text": self.text,
            "input": self.input,
            "output": self.output,
            "thoughts": self.thoughts,
        }


def task_steps(
    task_id: str, events: Sequence[TaskEvent], *, live: bool = True
) -> tuple[list[Step], dict[str, Step]]:
    """The model calls of a noeta task and, under each, its tools; and the
    step of each tool call by its id. ``live``: the task may still go on, so
    what has not ended is running rather than lost."""
    steps: list[Step] = []
    calls: dict[str, Step] = {}
    call: Step | None = None  # the model call without a reply yet
    last: Step | None = None  # the newest one: whose tools run
    asked: dict[str, dict[str, Any]] = {}  # the newest reply's tool calls
    for event in events:
        at, data = moment(event.at), event.data
        record = as_dict(data.get("data"))
        kind = event.type
        if kind == "ExtensionRecorded":
            kind = f"{data.get('extension')}/{data.get('kind')}"
        if call is not None and kind in ("ModelCalled", "TaskEnded"):
            call.end(at, "failed", _NO_REPLY)
            call = None
        if kind == "ModelCalled":
            call = last = Step(
                f"{task_id}:{event.seq}",
                "model",
                at,
                name=str(data.get("model") or ""),
                state="running",
            )
            steps.append(call)
        elif kind == "ModelReplied" and call is not None:
            response = as_dict(data.get("response"))
            message = as_dict(response.get("message"))
            call.end(at, "done", without_places(text_of(message)).strip())
            call.thoughts = "\n\n".join(thoughts_of(message)) or None
            call.tokens = _tokens(response.get("usage"))
            asked = {
                str(b.get("id")): b
                for b in message.get("content") or []
                if isinstance(b, dict) and b.get("type") == "tool_use"
            }
            call = None
        elif kind == "ToolStarted":
            use = as_dict(data.get("call"))
            call_id = str(use.get("id") or "")
            if (before := calls.get(call_id)) is not None and before.ended is None:
                before.end(at, "failed", _NO_RESULT)
            step = _tool(f"{task_id}:{event.seq}", at, use, last.id if last else None)
            steps.append(step)
            calls[call_id] = step
        elif kind == "ToolFinished":
            result = as_dict(data.get("result"))
            call_id = str(result.get("call_id") or "")
            step = calls.get(call_id)
            if step is None or step.ended is not None:
                # Refused, so it never started.
                use = asked.get(call_id, {})
                step = _tool(f"{task_id}:{event.seq}", at, use, last.id if last else None)
                steps.append(step)
                calls[call_id] = step
            step.output = text_of(result)
            step.end(at, "failed" if result.get("is_error") else "done")
        elif kind == "Compacted":
            steps.append(
                Step(
                    f"{task_id}:{event.seq}",
                    "summary",
                    at,
                    text=str(data.get("summary") or ""),
                    tokens=_tokens(data.get("usage")),
                )
            )
        elif call is not None and kind == "core/retry":
            # The same call is made again: what comes back is its reply.
            text = f"出错后重试 {record.get('error') or _NO_REPLY}"
            steps.append(Step(f"{task_id}:{event.seq}", "note", at, call.id, text=text))
        elif call is not None and kind == "core/turn_failed":
            why = [str(record[k]) for k in ("reason", "detail") if record.get(k)]
            call.end(at, "failed", ": ".join(why) or _NO_REPLY)
            call = None
        elif call is not None and kind == "core/turn_stopped":
            call.end(at, "done", str(record.get("partial") or "").strip())
            call = None
        elif call is not None and kind in ("core/turn_done", "core/continue"):
            # A reply that was dropped: empty, or cut off before it said anything.
            call.end(at, "done")
            call.tokens = _tokens(record.get("usage"))
            call = None
    if not live and events:
        for step in steps:
            if step.state == "running":
                step.end(moment(events[-1].at), "failed", step.text or _NO_RESULT)
    return steps, calls


def _tool(
    step_id: str, at: datetime, use: Mapping[str, Any], parent: str | None, root: str = ""
) -> Step:
    arg = as_dict(use.get("input"))
    return Step(
        step_id,
        "tool",
        at,
        parent,
        name=str(use.get("name") or ""),
        state="running",
        text=main_arg(arg, root),
        input=arg,
    )


def _tokens(usage: Any) -> SessionTokens | None:
    used = as_dict(usage)
    if not used:
        return None
    count = {k: int(used.get(k) or 0) for k in ("uncached", "cache_read", "cache_write", "output")}
    return SessionTokens(
        input=count["uncached"] + count["cache_read"] + count["cache_write"],
        cached=count["cache_read"],
        output=count["output"],
    )


def worker_steps(
    session: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    *,
    actor: dict[str, Any],
    tokens: SessionTokens | None = None,
    parent: str | None = None,
) -> list[Step]:
    """A Worker and, under it, its tools and thoughts; what it was told and
    said is in its entries."""
    session_id, root = str(session["id"]), str(session.get("cwd") or "")
    worker = Step(
        session_id,
        "worker",
        moment(session.get("started_at") or (records[0]["at"] if records else None)),
        parent,
        name=str(session.get("title") or session.get("branch") or actor["name"]),
        actor=actor,
        state=_WORKER_STATES.get(str(session.get("state")), "done"),
        tokens=tokens,
        session_id=session_id,
        runs=[],
        output=session.get("final_text") or None,
    )
    assert worker.runs is not None
    steps = [worker]
    calls: dict[str, Step] = {}
    newest: Step | None = None
    began: datetime | None = None

    def stop(at: datetime) -> None:
        for step in steps[1:]:
            if step.state == "running":
                step.end(at, "failed", step.text or _NO_RESULT)
        if worker.state != "running":
            worker.ended = at

    for record in records:
        event = as_dict(record.get("event"))
        at, step_id = moment(record.get("at")), f"{session_id}:{record.get('seq')}"
        began = began or at
        kind = event.get("type")
        if kind == "thought" and not event.get("partial") and str(event.get("text") or "").strip():
            text = str(event["text"]).strip()
            steps.append(Step(step_id, "thought", at, session_id, text=text))
        elif kind == "tool" and event.get("phase") == "start":
            use = {"name": event.get("name"), "input": event.get("arg")}
            newest = _tool(step_id, at, use, session_id, root)
            steps.append(newest)
            calls[str(event.get("call_id") or "")] = newest
        elif kind == "tool":
            step = calls.get(str(event.get("call_id") or "")) or newest
            if step is not None and step.ended is None:
                step.output = str(event.get("result") or "")
                step.end(at, "failed" if event.get("is_error") else "done")
        elif kind == "ended":
            worker.runs.append((began, at))
            began = None
            stop(at)
    if began is not None and worker.state == "running":
        worker.runs.append((began, None))
    elif began is not None:
        # Broken off: its engine never said that it ended.
        at = moment(session.get("ended_at") or records[-1]["at"])
        worker.runs.append((began, at))
        stop(at)
    if worker.state == "failed":
        worker.text = str(session.get("message") or "")
    return steps


def entry_steps(
    items: Sequence[Item],
    who: Callable[[Mapping[str, Any]], dict[str, Any]],
    *,
    parent: str | None = None,
    replies: bool = False,
) -> list[Step]:
    """The entries no call or tool stands for: what others said, asks and
    notes. ``who`` names the one a hand-off came from; ``replies`` keeps what
    the session itself said (a Worker's, whose model calls are not known)."""
    steps = []
    for item in items:
        entry, kind = item.entry, item.entry["kind"]
        actor = as_dict(entry.get("speaker"))
        if kind in ("message", "brief"):
            if not replies and (item.extra.get(REPLY) or actor.get("kind") == "agent"):
                if kind == "message":
                    continue
            step_kind: Kind = "message"
        elif kind == "handoff":
            handoff = as_dict(entry.get("handoff"))
            if handoff.get("direction") not in ("inbox", "child_ended"):
                continue
            step_kind, actor = "message", who(handoff)
        elif kind in ("ask", "output", "note"):
            step_kind = kind
        else:
            continue
        pictures = [picture["name"] for picture in entry.get("pictures") or []]
        text = "\n".join(filter(None, (entry.get("text"), *pictures)))
        step = Step(str(entry["id"]), step_kind, item.at, parent, actor=actor, text=text)
        if kind == "ask":
            step.ended = item.extra.get("answered_at")
            step.state = "running" if item.extra.get("open") else "done"
            step.output = item.extra.get("answer")
        steps.append(step)
    return steps


def running_at(tools: Iterable[Step], at: datetime, brief: str) -> Step | None:
    """The one of ``tools`` that ran at ``at``: what a Worker started with a
    shell command was started by. Of several at once, the one that says ``brief``."""
    found = [s for s in tools if s.at <= at and (not s.ended or at <= s.ended)]
    line = next(iter(brief.strip().splitlines()), "")
    said = [s for s in found if line and line in str(s.input)]
    return (said or found or [None])[-1]


def in_order(steps: Sequence[Step]) -> list[Step]:
    """Each step after what it is part of, its siblings by time."""
    known = {s.id for s in steps}
    under: dict[str | None, list[Step]] = {}
    for step in steps:
        under.setdefault(step.parent if step.parent in known else None, []).append(step)
    out: list[Step] = []
    waiting = sorted(under.get(None, []), key=lambda s: s.at, reverse=True)
    while waiting:
        step = waiting.pop()
        out.append(step)
        waiting += sorted(under.get(step.id, []), key=lambda s: s.at, reverse=True)
    return out


def seconds_worked(steps: Iterable[Step], now: datetime) -> float:
    """How long a model, a tool or a Worker was at it, overlaps once."""
    spans = [
        (start, end or (now if step.state == "running" else start))
        for step in steps
        if step.kind in ("model", "tool", "worker") and step.name not in _WAITS
        for start, end in step.runs or [(step.at, step.ended)]
    ]
    total = 0.0
    until: datetime | None = None
    for start, end in sorted(spans):
        begin = start if until is None else max(start, until)
        if end > begin:
            total += (end - begin).total_seconds()
            until = end
    return total
