"""Lanes and steps of a thing's trace (the shell's "过程" view).

One lane per participant (outside people, agents, each worker session, the
owner); steps in time order; a hand-off is a step on the giving lane that
names the receiving lane.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .values import Participant, TimelineEntry

OWNER_LANE = "owner"
OWNER_ACTOR: dict[str, Any] = {"kind": "owner", "id": "owner", "name": "你"}

LABEL_SPAWN = "启动（读写）"  # noqa: RUF001
LABEL_SPAWN_READ_ONLY = "启动（只读）"  # noqa: RUF001
LABEL_HAND_BACK = "返回结果"
LABEL_TELL = "追加消息"
LABEL_ANSWER_BACK = "回复"
LABEL_ASK = "待确认"


@dataclass(frozen=True, slots=True)
class Item:
    """A timeline entry of one member session."""

    session_id: str
    entry: TimelineEntry


def iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def _initial(name: str) -> str:
    stripped = name.lstrip("@").strip()
    return stripped[:1].upper() if stripped else "?"


class _Builder:
    def __init__(self, participants: Mapping[str, Participant]) -> None:
        self.participants = participants
        self.lanes: dict[str, dict[str, Any]] = {}
        self.steps: list[dict[str, Any]] = []

    # -- lanes -------------------------------------------------------------

    def lane(self, lane_id: str, actor: dict[str, Any], subtitle: str | None = None) -> str:
        if lane_id not in self.lanes:
            initial = _initial(str(actor.get("name") or "")) if actor["kind"] == "person" else None
            self.lanes[lane_id] = {
                "id": lane_id,
                "actor": actor,
                "subtitle": subtitle,
                "initial": initial,
            }
        return lane_id

    def owner_lane(self) -> str:
        return self.lane(OWNER_LANE, OWNER_ACTOR)

    def worker_lane(self, session_id: str) -> str | None:
        part = self.participants.get(session_id)
        if part is None:
            return None
        return self.lane(f"worker:{session_id}", part.actor, part.subtitle)

    def agent_lane(self, agent: dict[str, Any]) -> str:
        return self.lane(f"agent:{agent.get('id')}", agent)

    def speaker_lane(self, item: Item) -> str | None:
        speaker = item.entry.entry.get("speaker") or {}
        kind = speaker.get("kind")
        part = self.participants.get(item.session_id)
        if kind == "owner":
            return self.owner_lane()
        if kind == "person":
            subtitle = part.subtitle if part is not None else None
            return self.lane(f"person:{speaker.get('id')}", speaker, subtitle)
        if kind == "worker":
            return self.worker_lane(item.session_id)
        if kind == "agent":
            if part is not None and part.kind == "worker":
                return None
            return self.agent_lane(speaker)
        return self.home_lane(item.session_id)

    def home_lane(self, session_id: str) -> str | None:
        part = self.participants.get(session_id)
        if part is None:
            return None
        if part.kind == "worker":
            return self.worker_lane(session_id)
        return self.agent_lane(part.actor)

    # -- steps -------------------------------------------------------------

    def step(self, lane: str, kind: str, item: Item, **fields: Any) -> None:
        entry = item.entry.entry
        step: dict[str, Any] = {
            "lane": lane,
            "at": iso(item.entry.at),
            "kind": kind,
            "text": fields.pop("text", entry.get("text")),
            "session_id": item.session_id,
            "entry_id": entry.get("id"),
            "tools": [],
            "pending": False,
            "owner": False,
        }
        step.update(fields)
        self.steps.append(step)

    def handoff(self, lane: str, to_lane: str, label: str, item: Item, text: str | None) -> None:
        self.step(
            lane,
            "handoff",
            item,
            text=text or label,
            handoff_to_lane=to_lane,
            handoff_label=label,
        )

    def add(self, item: Item) -> None:
        entry = item.entry.entry
        kind = entry.get("kind")
        if kind == "message":
            self.message(item)
        elif kind == "tool":
            self.tool(item)
        elif kind == "handoff":
            self.hand(item)
        elif kind == "ask":
            self.ask(item)
        elif kind == "note":
            lane = self.home_lane(item.session_id)
            if lane is not None:
                self.step(lane, "note", item)

    def message(self, item: Item) -> None:
        if item.entry.extra.get("ask_answer"):
            return  # drawn with its ask
        lane = self.speaker_lane(item)
        if lane is None:
            return
        entry = item.entry.entry
        pictures = [one["name"] for one in entry.get("pictures") or []]
        text = "\n".join(filter(None, (entry.get("text"), *pictures)))
        speaker = entry.get("speaker") or {}
        if speaker.get("kind") == "agent" and entry.get("visible_in_chat"):
            part = self.participants.get(item.session_id)
            where = "群里" if part is not None and part.is_group else (part.title if part else "")
            text = f"回{where}：「{text}」"  # noqa: RUF001
        self.step(lane, "message", item, text=text, owner=speaker.get("kind") == "owner")

    def tool(self, item: Item) -> None:
        lane = self.speaker_lane(item)
        if lane is None:
            return
        entry = item.entry.entry
        calls = entry.get("tools") or ([entry["tool"]] if entry.get("tool") else [])
        lines = [_tool_line(call) for call in calls if isinstance(call, dict)]
        last = self.steps[-1] if self.steps else None
        if last is not None and last["lane"] == lane and last["kind"] == "tool":
            last["tools"].extend(lines)
            return
        self.step(lane, "tool", item, text=None, tools=lines)

    def hand(self, item: Item) -> None:
        entry = item.entry.entry
        payload = entry.get("handoff") or {}
        direction = payload.get("direction")
        home = self.home_lane(item.session_id)
        if home is None:
            return
        text = entry.get("text")
        if direction == "spawn":
            child = str(payload.get("child_session_id") or "")
            to_lane = self.worker_lane(child)
            if to_lane is not None:
                part = self.participants.get(child)
                label = LABEL_SPAWN_READ_ONLY if part and part.read_only else LABEL_SPAWN
                self.handoff(home, to_lane, label, item, text)
        elif direction == "child_ended":
            child = str(payload.get("child_session_id") or "")
            from_lane = self.worker_lane(child)
            if from_lane is not None:
                self.handoff(from_lane, home, LABEL_HAND_BACK, item, text)
        elif direction == "send":
            to_agent = payload.get("to_agent_id")
            if to_agent:
                to_lane = self.agent_lane(self._agent_actor(str(to_agent)))
                self.handoff(home, to_lane, LABEL_TELL, item, text)
        elif direction == "inbox" and item.entry.extra.get("answer"):
            from_agent = payload.get("from_agent_id")
            if from_agent:
                from_lane = self.agent_lane(self._agent_actor(str(from_agent)))
                self.handoff(from_lane, home, LABEL_ANSWER_BACK, item, text)

    def _agent_actor(self, agent_id: str) -> dict[str, Any]:
        lane = self.lanes.get(f"agent:{agent_id}")
        if lane is not None:
            return lane["actor"]
        for part in self.participants.values():
            if part.kind == "conversation" and part.actor.get("id") == agent_id:
                return part.actor
        return {"kind": "agent", "id": agent_id, "name": agent_id}

    def ask(self, item: Item) -> None:
        extra = item.entry.extra
        asker = self.speaker_lane(item) or self.home_lane(item.session_id)
        if asker is None:
            return
        owner = self.owner_lane()
        question = str(extra.get("question") or item.entry.entry.get("text") or "")
        self.handoff(asker, owner, LABEL_ASK, item, LABEL_ASK)
        self.step(owner, "ask", item, text=question, pending=bool(extra.get("open")))
        answer = extra.get("answer")
        if answer:
            answered = Item(
                item.session_id,
                TimelineEntry(
                    entry=item.entry.entry,
                    at=extra.get("answered_at") or item.entry.at,
                    cause_id=item.entry.cause_id,
                ),
            )
            self.step(owner, "message", answered, text=str(answer), owner=True)
            self.handoff(owner, asker, str(answer)[:24], answered, str(answer))


def _tool_line(call: Mapping[str, Any]) -> str:
    head = f"{call.get('name') or ''} {call.get('arg') or ''}".strip()
    result = str(call.get("result") or "").strip().splitlines()
    return f"{head}  {result[0]}" if result else head


def build(
    thing_id: str, participants: Mapping[str, Participant], items: Sequence[Item]
) -> dict[str, Any]:
    """The ``ThingTrace`` of ``items`` (already filtered to the thing and in
    time order)."""
    builder = _Builder(participants)
    for item in items:
        builder.add(item)
    lanes = [lane for key, lane in builder.lanes.items() if key != OWNER_LANE]
    if OWNER_LANE in builder.lanes:
        lanes.append(builder.lanes[OWNER_LANE])
    return {"thing_id": thing_id, "lanes": lanes, "steps": builder.steps}


def chain(participants: Mapping[str, Participant], items: Sequence[Item]) -> list[dict[str, Any]]:
    """Who the thing passed through, consecutive repeats collapsed; an ask
    hands to the owner."""
    actors: list[dict[str, Any]] = []
    builder = _Builder(participants)
    for item in items:
        entry = item.entry.entry
        if entry.get("kind") == "ask":
            lane: str | None = builder.owner_lane()
        elif item.entry.extra.get("ask_answer"):
            continue
        elif entry.get("kind") in ("message", "tool"):
            lane = builder.speaker_lane(item)
        else:
            continue
        if lane is None:
            continue
        actor = builder.lanes[lane]["actor"]
        if not actors or actors[-1] != actor:
            actors.append(actor)
    return actors
