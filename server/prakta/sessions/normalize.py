# ruff: noqa: RUF001
"""noeta task logs and worker events as ``SessionEntry`` timelines.

Entries carry the shell's vocabulary (schemas/api.yaml ``SessionEntry``):
owner messages, agent replies, outside people with their sender, hand-offs
between agents and workers (``side_talk``), tool calls folded into cards,
asks and notes. Each entry is numbered in log order, so a timeline only
grows at its end and ids stay stable as entries arrive.
"""

from __future__ import annotations

import html
import re
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from noeta.toolkit.notices import NOTICE_GUARD

from prakta.asks import classify_failure, failure_wording, noeta_ask_id, worker_ask_id
from prakta.noeta_host import TaskEvent
from prakta.routing import with_pictures, without_notes, without_places
from prakta.things import Cause, Start
from prakta.workers import WORKER_TAIL

from .answers import ENDED, FINAL, OPENS, REPLY, WAKES

OWNER: dict[str, Any] = {"kind": "owner", "id": "owner", "name": "你"}
SYSTEM: dict[str, Any] = {"kind": "system", "id": "system", "name": "Prakta"}
#: How much of a tool call's result, and of each string in its input, an
#: entry carries; ``Sessions.tool_call`` returns the call whole.
INLINE_CHARS = 1500
ROUTING_EXTENSION = "prakta_routing"
ASK_TOOL = "AskUserQuestion"
ASK_OWNER_TOOL = "ask_owner"
POST_TOOL = "post_to_chat"
#: The second as conversations before it was renamed have it.
TELL_TOOLS = ("tell_bot", "tell_agent")

_FRAME = re.compile(
    r"<channel(?P<attrs>(?:\s+[a-z_]+=\"[^\"]*\")*)>\n(?P<body>.*?)\n</channel>", re.S
)
_ATTR = re.compile(r"([a-z_]+)=\"([^\"]*)\"")
_OWNER_VIA = re.compile(r"\n\n\(sent by your owner via ([^)]+)\)\s*$")
_MAIN_ARGS = (
    *("command", "file_path", "path", "pattern", "url", "query"),
    *("title", "description", "prompt", "text"),
)
_WORKER_TAIL = re.compile(r"\s*" + re.escape(WORKER_TAIL).replace(r"\{\}", r"[^\n]+") + r"\s*$")
_NOTICE_FIELD = re.compile(r"<(status|summary)>(.*?)</\1>", re.S)
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")
_HEADING = re.compile(r"^#{1,6}\s+", re.M)


@dataclass(slots=True)
class Item:
    """One entry being built: the ``SessionEntry`` dict without id/seq, its
    time, the cause of the conversation turn it is in, and what a trace
    needs beyond the entry (``extra``)."""

    entry: dict[str, Any]
    at: datetime
    cause_id: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _at(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, int | float):
        return datetime.fromtimestamp(float(value), UTC)
    if isinstance(value, str) and value:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def main_arg(arg: Mapping[str, Any], root: str = "") -> str:
    """A tool call's argument as the shell renders it, with the worktree
    root (``root``) left off so paths read relative to the branch."""
    prefix = root.rstrip("/") + "/" if root else ""

    def shown(value: str) -> str:
        return value.removeprefix(prefix) if prefix else value

    for key in _MAIN_ARGS:
        value = arg.get(key)
        if isinstance(value, str) and value:
            return shown(value)
    for value in arg.values():
        if isinstance(value, str) and value:
            return shown(value)
    return ""


def short(text: str, limit: int = INLINE_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def clip(value: Any, limit: int = INLINE_CHARS) -> tuple[Any, bool]:
    """``value`` with every string longer than ``limit`` cut, and whether one was."""
    if isinstance(value, str):
        return (value, False) if len(value) <= limit else (value[: limit - 1] + "…", True)
    if isinstance(value, dict):
        pairs = {key: clip(item, limit) for key, item in value.items()}
        return {key: p[0] for key, p in pairs.items()}, any(p[1] for p in pairs.values())
    if isinstance(value, list):
        listed = [clip(item, limit) for item in value]
        return [p[0] for p in listed], any(p[1] for p in listed)
    return value, False


def new_call(
    name: str, arg: Mapping[str, Any], root: str = ""
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A running ``ToolCall`` as an entry carries it, and the same call uncut."""
    shown, cut = clip(dict(arg))
    tool: dict[str, Any] = {
        "name": name,
        "arg": main_arg(arg, root),
        "status": "running",
        "result": None,
        "input": shown,
    }
    whole = {**tool, "input": dict(arg)}
    if cut:
        tool["cut"] = True
    return tool, whole


def finish_call(tool: dict[str, Any], whole: dict[str, Any], result: str, *, error: bool) -> None:
    text = result.strip()
    status = "error" if error else "completed"
    tool.update(status=status, result=short(text) or None)
    whole.update(status=status, result=text or None)
    if text:
        tool["result_lines"] = whole["result_lines"] = text.count("\n") + 1
    if tool["result"] != whole["result"]:
        tool["cut"] = True


def add_call(card: Item, call: tuple[dict[str, Any], dict[str, Any]]) -> None:
    card.entry["tools"].append(call[0])
    card.extra["whole"].append(call[1])


def whole_of(card: Item, tool: dict[str, Any]) -> dict[str, Any]:
    index = next(i for i, t in enumerate(card.entry["tools"]) if t is tool)
    return card.extra["whole"][index]


def add_thought(card: Item, text: str) -> None:
    """Reasoning between two calls of one card stays in it, before the call
    it led to, so a run of calls is still one card."""
    card.entry.setdefault("thoughts", []).append({"after": len(card.entry["tools"]), "text": text})


def _thoughts_of(message: Mapping[str, Any]) -> list[str]:
    return [
        text
        for block in message.get("content") or []
        if isinstance(block, dict)
        and block.get("type") == "thinking"
        and (text := str(block.get("text") or "").strip())
    ]


def duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 1:
        return "不到 1 秒"
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} 秒"
    return f"{round(seconds / 60)} 分钟"


def parse_frames(text: str) -> list[tuple[dict[str, str], str]]:
    """The ``<channel ...>`` frames routing wraps outside writers' messages
    in: their attributes and unescaped bodies."""
    out = []
    for match in _FRAME.finditer(text):
        attrs = {k: html.unescape(v) for k, v in _ATTR.findall(match.group("attrs"))}
        body = (
            match.group("body")
            .replace("&lt;channel", "<channel")
            .replace("&lt;/channel", "</channel")
        )
        out.append((attrs, body))
    return out


def hand_back_text(text: str) -> str:
    """A worker's hand-back as the bubble shows it: no session-id tail, no
    Markdown emphasis or heading marks (the bubble is plain clamped text)."""
    text = _WORKER_TAIL.sub("", text)
    return _HEADING.sub("", _EMPHASIS.sub(r"\2", text)).strip()


def _text_of(message: Mapping[str, Any]) -> str:
    return "".join(
        str(block.get("text") or "")
        for block in message.get("content") or []
        if isinstance(block, dict) and block.get("type") == "text"
    )


@dataclass(frozen=True, slots=True)
class Conversation:
    """What a conversation timeline is built from besides its noeta logs."""

    session_id: str
    agent: dict[str, Any]
    place_kind: str
    channel: str
    is_group: bool
    causes: Mapping[tuple[str, int], Cause]
    deliveries: Mapping[tuple[str, int], Mapping[str, Any]]
    starts: Sequence[Start]
    asks: Sequence[Mapping[str, Any]]
    workers: Mapping[str, Mapping[str, Any]]
    agent_conversations: Mapping[str, str]
    #: Every version of an output handed over here, with ``actor`` who did.
    outputs: Sequence[Mapping[str, Any]] = ()

    @property
    def chat(self) -> bool:
        return self.place_kind == "chat"


class _Turn:
    def __init__(self) -> None:
        self.open = False
        self.cause: Cause | None = None
        self.card: Item | None = None
        self.calls: dict[str, dict[str, Any]] = {}
        self.started: dict[str, float] = {}


def output_entry(output: Mapping[str, Any]) -> dict[str, Any]:
    """One version of an output, where it was handed over."""
    return {
        "speaker": output["actor"],
        "kind": "output",
        "text": output["title"],
        "output": {
            "id": output["output_id"],
            "version": output["version"],
            "kind": output["kind"],
            "name": output["name"],
        },
        "side_talk": False,
    }


class ConversationTimeline:
    """Folds a conversation's segment logs into entries."""

    def __init__(self, conv: Conversation) -> None:
        self.conv = conv
        self.items: list[Item] = []
        #: Who speaks for the Bot in the log being folded.
        self.agent = conv.agent
        self.starts_by_call = {(s.task_id, s.call_id): s for s in conv.starts if s.call_id}
        # Done with a shell command, so in no log: placed by their time.
        self.unlogged: deque[tuple[datetime, Start | Mapping[str, Any]]] = deque(
            sorted(
                [(s.created_at, s) for s in conv.starts if not s.call_id]
                + [(o["created_at"], o) for o in conv.outputs],
                key=lambda placed: placed[0],
            )
        )
        self.placed_asks: set[str] = set()

    # -- helpers -------------------------------------------------------------

    def _add(self, turn: _Turn, at: datetime, entry: dict[str, Any], **extra: Any) -> Item:
        item = Item(entry, at, turn.cause.id if turn.cause else None, dict(extra))
        self.items.append(item)
        return item

    def _close_card(self, turn: _Turn) -> None:
        turn.card = None
        turn.calls = {}

    def _agent_side(self) -> bool:
        return self.conv.place_kind == "agent"

    # -- folding -------------------------------------------------------------

    def fold(self, task_id: str, events: Sequence[TaskEvent]) -> None:
        delivered = {
            int((e.data.get("data") or {}).get("through") or 0)
            for e in events
            if e.type == "ExtensionRecorded"
            and e.data.get("extension") == ROUTING_EXTENSION
            and e.data.get("kind") == "delivered"
        }
        turn = _Turn()
        for event in events:
            at = _at(event.at)
            data = event.data
            self._place_unlogged(turn, at)
            if event.type == "InputTaken":
                self._input(turn, task_id, at, data)
            elif event.type == "ModelReplied":
                message = (data.get("response") or {}).get("message") or {}
                text = _text_of(message).strip()
                if text:
                    self._close_card(turn)
                for thought in _thoughts_of(message):
                    self._thought(turn, at, thought)
                if text:
                    self._reply(turn, at, text, posted=event.seq in delivered)
            elif event.type == "ToolStarted":
                self._tool_started(turn, task_id, at, data.get("call") or {}, event.at)
            elif event.type == "ToolFinished":
                self._tool_finished(turn, data.get("result") or {}, event.at)
            elif event.type == "Waiting":
                self._close_card(turn)
                on = data.get("on")
                if on in ("approval", "question"):
                    for request_id in data.get("ids") or []:
                        self._ask(turn, at, noeta_ask_id(task_id, str(request_id)))
                elif on == "input":
                    turn.open = False
            elif event.type == "TaskEnded":
                self._close_card(turn)
                turn.open = False
                if data.get("status") == "failed" and data.get("error"):
                    self._note(turn, at, f"已停止：{data['error']}")
            elif event.type == "ExtensionRecorded" and data.get("extension") == "core":
                if data.get("kind") == "turn_failed":
                    record = data.get("data") or {}
                    reason = ": ".join(
                        str(x) for x in (record.get("reason"), record.get("detail")) if x
                    )
                    if classify_failure(reason) == "no_model":
                        reason = failure_wording("no_model", who="", message=reason).title
                    self._close_card(turn)
                    self._note(turn, at, f"未完成：{reason}")
                elif data.get("kind") == "turn_stopped":
                    # Stopped mid-reply: what streamed stays in the conversation.
                    partial = str((data.get("data") or {}).get("partial") or "").strip()
                    self._close_card(turn)
                    if partial:
                        self._reply(turn, at, partial, posted=False)
                    self._note(turn, at, "已停止")
            self._place_asks(turn, task_id, event.seq)

    def finish(self) -> list[Item]:
        """Asks not raised in a log of this conversation (a sub-agent's,
        a model failure) go after the events they were raised at."""
        turn = _Turn()
        self._place_unlogged(turn, None)
        for ask in self.conv.asks:
            if ask["id"] not in self.placed_asks:
                self.placed_asks.add(ask["id"])
                self._ask(turn, _at(ask["created_at"]), ask["id"])
        return self.items

    def _place_unlogged(self, turn: _Turn, until: datetime | None) -> None:
        while self.unlogged and (until is None or self.unlogged[0][0] <= until):
            at, what = self.unlogged.popleft()
            if isinstance(what, Start):
                self._started(turn, at, what)
            else:
                self._add(turn, at, output_entry(what))

    def _started(self, turn: _Turn, at: datetime, start: Start) -> None:
        if start.session_kind == "conversation":
            self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "task",
                    "text": start.text or None,
                    "task_id": start.session_id,
                    "side_talk": self.conv.chat,
                },
            )
            return
        worker = self.conv.workers.get(start.session_id) or {}
        where = "/".join(x for x in (worker.get("project_id"), worker.get("branch")) if x)
        self._add(
            turn,
            at,
            {
                "speaker": self.agent,
                "kind": "handoff",
                "text": start.text or None,
                "handoff": {
                    "direction": "spawn",
                    "child_session_id": start.session_id,
                    "child_worker": worker.get("worker"),
                    "cwd": where or worker.get("cwd") or None,
                },
                "side_talk": True,
            },
        )

    def _place_asks(self, turn: _Turn, task_id: str, seq: int) -> None:
        for ask in self.conv.asks:
            if ask["id"] in self.placed_asks:
                continue
            if (ask["root_task_id"] or ask["task_id"]) == task_id and 0 < ask["position"] <= seq:
                self._ask(turn, _at(ask["created_at"]), ask["id"])

    def _input(self, turn: _Turn, task_id: str, at: datetime, data: Mapping[str, Any]) -> None:
        says = [
            item
            for item in data.get("items") or []
            if isinstance(item, dict) and (item.get("body") or {}).get("kind") == "message"
        ]
        if not says:
            return
        self._close_card(turn)
        if not turn.open:
            turn.open = True
            cause = self.conv.causes.get((task_id, int(says[0].get("seq") or 0)))
            # A notice comes from nobody: the turn it opens goes on with the last one's cause.
            if cause is not None or not _is_notice(says[0]):
                turn.cause = cause
        for item in says:
            seq = int(item.get("seq") or 0)
            message = (item.get("body") or {}).get("message") or {}
            self._inbound(
                turn,
                _at(item.get("at")) if item.get("at") else at,
                _text_of(message),
                self.conv.causes.get((task_id, seq)),
                self.conv.deliveries.get((task_id, seq)),
            )

    def _inbound(
        self,
        turn: _Turn,
        at: datetime,
        text: str,
        cause: Cause | None,
        delivery: Mapping[str, Any] | None,
    ) -> None:
        text = without_notes(text)
        if text.startswith(NOTICE_GUARD):
            said, ended = _background_note(text)
            note = self._note(turn, at, said, icon="clock")
            note.entry["side_talk"] = note.extra[WAKES] = True
            note.extra[ENDED] = ended
            return
        kind = cause.kind if cause else str((delivery or {}).get("cause_kind") or "")
        speaker = (delivery or {}).get("speaker") or (cause.speaker if cause else None)
        chat = self.conv.chat
        if kind == "channel_message":
            frames = parse_frames(text) or [({}, text)]
            for attrs, body in frames:
                if attrs.get("role") == "owner":
                    who: dict[str, Any] = dict(OWNER)
                elif attrs:
                    source = attrs.get("source") or self.conv.channel
                    who = {
                        "kind": "person",
                        "id": f"person:{source}:{attrs.get('sender_id') or attrs.get('sender')}",
                        "name": attrs.get("sender") or attrs.get("sender_id") or "",
                    }
                else:
                    who = dict(speaker or {"kind": "person", "id": "person", "name": ""})
                self._add(
                    turn,
                    at,
                    {
                        "speaker": who,
                        "kind": "message",
                        "text": body,
                        "visible_in_chat": True,
                        "side_talk": False,
                    },
                    **{OPENS: True},
                )
        elif kind == "agent_message":
            frames = parse_frames(text)
            body = frames[-1][1] if frames else text
            from_agent = (frames[-1][0].get("sender_id") if frames else "") or str(
                (speaker or {}).get("id") or ""
            )
            answer = bool(cause and cause.metadata.get("answer"))
            self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "handoff",
                    "text": body,
                    "handoff": {
                        "direction": "inbox",
                        "from_session_id": cause.ref if cause else None,
                        "from_agent_id": from_agent or None,
                    },
                    "side_talk": True,
                },
                answer=answer,
                **{WAKES if answer else OPENS: True},
            )
        elif kind == "worker_session":
            child = cause.ref if cause else ""
            # One delivered before reports were framed is the plain text.
            frames = parse_frames(text)
            worker = self.conv.workers.get(child) or {}
            report = [
                {"label": str(r.get("label") or ""), "text": str(r.get("text") or "")}
                for r in worker.get("report") or []
                if isinstance(r, dict)
            ]
            self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "handoff",
                    "text": hand_back_text(frames[-1][1] if frames else text),
                    "handoff": {
                        "direction": "child_ended",
                        "child_session_id": child or None,
                        "child_worker": worker.get("worker"),
                        "report": report,
                    },
                    "side_talk": True,
                },
                **{WAKES: True},
            )
        elif kind == "schedule":
            self._note(turn, at, text, icon="clock").extra[OPENS] = True
        elif kind == "task":
            self._about_task(turn, at, cause)
        elif kind == "ask_answer" and (asked := self._asked(cause, delivery)) is not None:
            self._add(
                turn,
                at,
                {
                    "speaker": dict(OWNER),
                    "kind": "message",
                    "text": asked["answer"] or text,
                    "side_talk": chat or self._agent_side(),
                    "ask_id": asked["id"],
                },
                ask_answer=asked["id"],
                **{OPENS: True},
            )
        else:
            via = None
            match = _OWNER_VIA.search(text)
            if match:
                via, text = match.group(1), text[: match.start()]
            elif delivery and delivery.get("via") not in (None, "", "web"):
                via = str(delivery["via"])
            self._add(
                turn,
                at,
                {
                    "speaker": dict(OWNER),
                    "kind": "message",
                    "text": text,
                    "via": via,
                    "signature": None,
                    "side_talk": chat or self._agent_side(),
                },
                **{OPENS: True},
            )

    def _about_task(self, turn: _Turn, at: datetime, cause: Cause | None) -> None:
        """What a task was opened with, that one opened from here is done, or
        that this one has another Bot now."""
        told = cause.metadata if cause else {}
        what, said = told.get("what"), str(told.get("text") or "")
        if what == "opened":
            self._add(
                turn,
                at,
                {"speaker": self.agent, "kind": "brief", "text": said, "side_talk": False},
                **{OPENS: True},
            )
        elif what == "done":
            self._add(
                turn,
                at,
                {
                    "speaker": dict(SYSTEM),
                    "kind": "note",
                    "text": f"「{said}」已完成",
                    "task_id": cause.ref if cause else None,
                    "side_talk": self.conv.chat,
                },
                **{OPENS: True},
            )
        elif what == "handed_over":
            self._note(turn, at, f"已转交 {self.agent['name']}").extra[OPENS] = True

    def _asked(
        self, cause: Cause | None, delivery: Mapping[str, Any] | None
    ) -> Mapping[str, Any] | None:
        """The ask an ``ask_answer`` message answers."""
        ref = cause.ref if cause else str((delivery or {}).get("ref") or "")
        return next((a for a in self.conv.asks if a["id"] == ref), None)

    def _reply(self, turn: _Turn, at: datetime, text: str, *, posted: bool) -> None:
        entry: dict[str, Any] = {"speaker": self.agent, "kind": "message", "text": text}
        if self.conv.chat:
            entry["visible_in_chat"] = posted
            entry["side_talk"] = not posted
            if posted:
                entry["signature"] = {"sent_as_owner_account": False, "via": self.conv.channel}
                entry["via"] = self.conv.channel
        else:
            entry["side_talk"] = self._agent_side()
        self._add(turn, at, entry, **{REPLY: True})

    def _tool_started(
        self, turn: _Turn, task_id: str, at: datetime, call: Mapping[str, Any], started: float
    ) -> None:
        name = str(call.get("name") or "")
        arg = as_dict(call.get("input"))
        call_id = str(call.get("id") or "")
        start = self.starts_by_call.get((task_id, call_id))
        if start is not None:
            self._close_card(turn)
            self._started(turn, at, start)
            return
        if name == POST_TOOL:
            self._close_card(turn)
            self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "message",
                    "text": str(arg.get("text") or ""),
                    "visible_in_chat": True,
                    "side_talk": False,
                    "signature": {"sent_as_owner_account": False, "via": self.conv.channel or None},
                },
            )
            return
        if name in TELL_TOOLS:
            self._close_card(turn)
            to_agent = str(arg.get("bot") or arg.get("agent") or "")
            self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "handoff",
                    "text": str(arg.get("message") or ""),
                    "handoff": {
                        "direction": "send",
                        "to_session_id": self.conv.agent_conversations.get(to_agent),
                        "to_agent_id": to_agent or None,
                    },
                    "side_talk": True,
                },
            )
            return
        if name == ASK_TOOL:
            self._close_card(turn)
            return
        if name == ASK_OWNER_TOOL:
            self._close_card(turn)
            ask_id = noeta_ask_id(task_id, call_id)
            if any(a["id"] == ask_id for a in self.conv.asks):
                self._ask(turn, at, ask_id)
            return
        step = new_call(name, arg)
        tool = step[0]
        if turn.card is None:
            turn.card = self._add(
                turn,
                at,
                {
                    "speaker": self.agent,
                    "kind": "tool",
                    "tool": tool,
                    "tools": [tool],
                    "duration": None,
                    "live": True,
                    "side_talk": self.conv.chat or self._agent_side(),
                    "visible_in_chat": False if self.conv.chat else None,
                },
                started=started,
                whole=[step[1]],
            )
        else:
            add_call(turn.card, step)
            turn.card.entry["live"] = True
        turn.calls[call_id] = tool

    def _tool_finished(self, turn: _Turn, result: Mapping[str, Any], finished: float) -> None:
        tool = turn.calls.get(str(result.get("call_id") or ""))
        if tool is None or turn.card is None:
            return
        card = turn.card
        finish_call(
            tool, whole_of(card, tool), _text_of(result), error=bool(result.get("is_error"))
        )
        card.entry["live"] = any(t["status"] == "running" for t in card.entry["tools"])
        card.entry["duration"] = duration(finished - float(card.extra.get("started") or finished))

    def _ask(self, turn: _Turn, at: datetime, ask_id: str) -> None:
        self.placed_asks.add(ask_id)
        ask = next((a for a in self.conv.asks if a["id"] == ask_id), None)
        self._add(
            turn,
            at,
            {
                "speaker": self.agent,
                "kind": "ask",
                "ask_id": ask_id,
                "text": ask["question"] if ask else None,
                "side_talk": self.conv.chat,
            },
            **ask_extra(ask),
        )

    def _note(self, turn: _Turn, at: datetime, text: str, icon: str | None = None) -> Item:
        return self._add(
            turn, at, {"speaker": dict(SYSTEM), "kind": "note", "text": text, "icon": icon}
        )

    def _thought(self, turn: _Turn, at: datetime, text: str) -> None:
        if turn.card is not None:
            add_thought(turn.card, text)
            return
        self._add(
            turn,
            at,
            {
                "speaker": self.agent,
                "kind": "thought",
                "text": text,
                "side_talk": self.conv.chat or self._agent_side(),
            },
        )


def _is_notice(item: Mapping[str, Any]) -> bool:
    message = (item.get("body") or {}).get("message") or {}
    return without_notes(_text_of(message)).startswith(NOTICE_GUARD)


def _background_note(notice: str) -> tuple[str, str]:
    """noeta's notice to the agent that what it left running ended or
    has something to say, in a line for the owner; and the title of what ended."""
    said = {tag: html.unescape(body) for tag, body in _NOTICE_FIELD.findall(notice)}
    summary = said.get("summary", "")
    named = re.search(r'"(.+)"', summary)
    what = f"后台任务「{named.group(1)}」" if named else "后台任务"
    status = said.get("status", "")
    line = {"completed": f"{what}已完成", "": f"{what}有新消息"}.get(status, f"{what}未完成")
    return line, named.group(1) if named and status else ""


def ask_extra(ask: Mapping[str, Any] | None) -> dict[str, Any]:
    if ask is None:
        return {"open": True}
    return {
        "question": ask["question"],
        "open": ask["status"] == "open",
        "answer": without_places(ask["answer"] or "") or None,
        "answered_at": ask["answered_at"],
    }


@dataclass(frozen=True, slots=True)
class WorkerContext:
    session: Mapping[str, Any]
    actor: dict[str, Any]
    start: Start | None
    starter: dict[str, Any] | None
    asks: Sequence[Mapping[str, Any]]
    #: Who told it something, from what the log keeps of them.
    who: Callable[[Mapping[str, Any]], dict[str, Any]] = dict


def _repeats(item: Item, text: str) -> bool:
    return bool(item.extra.get(REPLY)) and str(item.entry["text"]).strip() == text.strip()


def worker_timeline(ctx: WorkerContext, records: Sequence[Mapping[str, Any]]) -> list[Item]:
    """A worker session's unified events as entries; the brief that started
    it comes first, from whoever started it."""
    items: list[Item] = []
    session = ctx.session
    run_id = str(session.get("run_id") or "")
    root = str(session.get("cwd") or "")
    if ctx.start is not None and ctx.start.text:
        items.append(
            Item(
                {
                    "speaker": ctx.starter or dict(OWNER),
                    "kind": "message",
                    "text": ctx.start.text,
                    "side_talk": False,
                },
                _at(ctx.start.created_at),
                extra={OPENS: True},
            )
        )
    asks = {a["id"]: a for a in ctx.asks}
    #: Where the runs after the first begin.
    runs: list[int] = []
    card: Item | None = None
    calls: dict[str, dict[str, Any]] = {}
    for record in records:
        event = record.get("event")
        if not isinstance(event, dict):
            payload = as_dict(record.get("payload"))
            event = {"type": record.get("type"), **(payload or {})}
        at = _at(record.get("at"))
        kind = event.get("type")
        if kind == "said" and not event.get("partial") and str(event.get("text") or "").strip():
            card = None
            items.append(
                Item(
                    {
                        "speaker": ctx.actor,
                        "kind": "message",
                        "text": event["text"],
                        "side_talk": False,
                    },
                    at,
                    extra={REPLY: True},
                )
            )
        elif kind == "told":
            card = None
            by = as_dict(record.get("speaker"))
            entry = {"speaker": dict(OWNER), "kind": "message", "side_talk": False}
            if by.get("kind") == "system":
                entry = {"speaker": dict(SYSTEM), "kind": "note"}
            elif by.get("kind") in ("agent", "worker"):
                entry["speaker"] = ctx.who(by)
            items.append(Item({**entry, "text": event["text"]}, at, extra={OPENS: True}))
        elif kind == "thought" and not event.get("partial"):
            text = str(event.get("text") or "").strip()
            if text and card is not None:
                add_thought(card, text)
            elif text:
                items.append(
                    Item(
                        {"speaker": ctx.actor, "kind": "thought", "text": text, "side_talk": False},
                        at,
                    )
                )
        elif kind == "tool":
            call_id = str(event.get("call_id") or "")
            if event.get("phase") == "start":
                call = new_call(str(event.get("name") or ""), as_dict(event.get("arg")), root)
                tool = call[0]
                if card is None:
                    card = Item(
                        {
                            "speaker": ctx.actor,
                            "kind": "tool",
                            "tool": tool,
                            "tools": [tool],
                            "duration": None,
                            "live": True,
                        },
                        at,
                        extra={"started": at, "whole": [call[1]]},
                    )
                    items.append(card)
                else:
                    add_call(card, call)
                    card.entry["live"] = True
                calls[call_id] = tool
            else:
                tool = calls.get(call_id)
                if tool is None and card is not None and card.entry["tools"]:
                    tool = card.entry["tools"][-1]
                if tool is not None and card is not None:
                    finish_call(
                        tool,
                        whole_of(card, tool),
                        str(event.get("result") or ""),
                        error=bool(event.get("is_error")),
                    )
                    card.entry["live"] = any(t["status"] == "running" for t in card.entry["tools"])
                    started = card.extra.get("started") or at
                    card.entry["duration"] = duration((at - started).total_seconds())
        elif kind == "asked":
            card = None
            ask_id = worker_ask_id(run_id, str(event.get("ask_id") or record.get("seq")))
            ask = asks.get(ask_id)
            items.append(
                Item(
                    {
                        "speaker": ctx.actor,
                        "kind": "ask",
                        "ask_id": ask_id,
                        "text": ask["question"] if ask else _asked_text(event),
                        "side_talk": False,
                    },
                    at,
                    extra=ask_extra(ask) if ask else {"question": _asked_text(event), "open": True},
                )
            )
        elif kind == "ended":
            card = None
            report = [
                {"label": str(r.get("label") or ""), "text": str(r.get("text") or "")}
                for r in session.get("report") or []
                if isinstance(r, dict)
            ]
            text = str(event.get("final_text") or "") or "。".join(r["text"] for r in report)
            # The engines' final text repeats a reply, mostly the one they last said.
            since = runs[-1] if runs else 0
            said = next((i for i in reversed(items[since:]) if _repeats(i, text)), None)
            if said is not None:
                said.extra[FINAL] = True
                if report:
                    said.entry["report"] = report
            elif text:
                final: dict[str, Any] = {"speaker": ctx.actor, "kind": "message", "text": text}
                if report:
                    final["report"] = report
                items.append(Item(final, at, extra={REPLY: True}))
            if event.get("failure"):
                items.append(
                    Item(
                        {
                            "speaker": dict(SYSTEM),
                            "kind": "note",
                            "text": f"已停止：{event.get('message') or event['failure']}",
                        },
                        at,
                    )
                )
            runs.append(len(items))
    for index in runs:
        if index < len(items):
            items[index].extra[OPENS] = True
    placed = {i.entry.get("ask_id") for i in items}
    for ask in ctx.asks:
        if ask["id"] not in placed:
            items.append(
                Item(
                    {
                        "speaker": ctx.actor,
                        "kind": "ask",
                        "ask_id": ask["id"],
                        "text": ask["question"],
                        "side_talk": False,
                    },
                    _at(ask["created_at"]),
                    extra=ask_extra(ask),
                )
            )
    return items


def _asked_text(event: Mapping[str, Any]) -> str:
    questions = [q for q in event.get("questions") or [] if isinstance(q, dict)]
    return "\n\n".join(str(q.get("question") or "") for q in questions) or str(
        event.get("title") or ""
    )


def number(session_id: str, items: Sequence[Item]) -> list[Item]:
    """Give each entry its id and seq (log order), and its text as people read
    it: files by name, the pictures of a message apart from it."""
    for seq, item in enumerate(items, 1):
        if text := item.entry.get("text"):
            if item.entry["kind"] in ("message", "brief"):
                item.entry["text"], pictures = with_pictures(text)
                if pictures:
                    item.entry["pictures"] = pictures
            else:
                item.entry["text"] = without_places(text)
        item.entry["id"] = f"{session_id}#{seq}"
        item.entry["seq"] = seq
        item.entry["at"] = item.at.isoformat()
    return list(items)
