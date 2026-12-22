"""Value types the things block shares with the blocks that feed it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

CauseKind = Literal[
    "channel_message", "owner", "worker_session", "ask_answer", "agent_message", "schedule"
]
StartKind = Literal["channel_message", "owner", "conversation_turn", "terminal", "schedule"]
SessionKind = Literal["conversation", "worker"]

CAUSE_KINDS: frozenset[str] = frozenset(
    {"channel_message", "owner", "worker_session", "ask_answer", "agent_message", "schedule"}
)
START_KINDS: frozenset[str] = frozenset(
    {"channel_message", "owner", "conversation_turn", "terminal", "schedule"}
)
#: Causes that open a thing of their own when the turn they open starts,
#: tells or asks something.
ROOT_KINDS: frozenset[str] = frozenset({"channel_message", "owner", "schedule"})


@dataclass(frozen=True, slots=True)
class Cause:
    """One recorded wake cause: the message delivered into a conversation
    task at inbox seq ``turn_seq``. ``mid_turn`` causes joined a running
    turn and attribute nothing."""

    id: int
    session_id: str
    task_id: str
    turn_seq: int
    kind: str
    ref: str
    mid_turn: bool
    text: str
    speaker: dict[str, Any] | None
    root_id: str
    thing_id: str
    metadata: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Start:
    """What started a session; a worker started in a conversation turn
    names that turn's cause (``parent_cause_id``) and the tool call."""

    session_id: str
    session_kind: str
    started_by: str
    ref: str
    from_session_id: str
    task_id: str
    call_id: str
    parent_cause_id: int | None
    root_id: str
    thing_id: str
    text: str
    metadata: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Participant:
    """A session as a thing shows it: who acts there, where, and whether it
    is doing something right now (``busy``)."""

    session_id: str
    kind: str
    actor: dict[str, Any]
    title: str
    subtitle: str | None = None
    busy: bool = False
    last_at: datetime | None = None
    parent_session_id: str | None = None
    is_group: bool = False
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    """A ``SessionEntry`` (schemas/api.yaml) with its time and, for a
    conversation, the cause of the turn it happened in."""

    entry: dict[str, Any]
    at: datetime
    cause_id: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class ThingSource(Protocol):
    """Session facts and timelines the things block reads to derive status,
    result and trace; the sessions block provides it."""

    async def participant(self, session_id: str, kind: str) -> Participant | None: ...

    async def timeline(self, session_id: str, kind: str) -> Sequence[TimelineEntry]: ...
