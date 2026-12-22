"""Shared value vocabulary for values that reach the shell and the schemas.

These frozen dataclasses are the one home for the names the API agent mirrors
in ``schemas/api.yaml``; keep them byte-compatible with
``schemas/events.schema.json`` and ``schemas/machine.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ActorKind = Literal["owner", "agent", "worker", "person", "system"]
PlaceKind = Literal["web", "chat", "branch"]
SessionKind = Literal["message", "tool", "ask", "note", "handoff"]
ThingStatus = Literal["waiting", "running", "done"]


@dataclass(frozen=True, slots=True)
class ActorRef:
    """Who an event belongs to. ``id`` is namespaced by ``kind`` where needed
    (e.g. ``person:<platform>:<external_id>``)."""

    kind: ActorKind
    id: str
    name: str = ""
    color: str = ""


@dataclass(frozen=True, slots=True)
class Place:
    """Where a session happens: the web shell, an outside chat, or a branch."""

    kind: PlaceKind
    # chat: channel id + platform chat id; branch: project id + branch name.
    channel: str = ""
    chat_id: str = ""
    project_id: str = ""
    branch: str = ""
    title: str = ""


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One tool invocation inside a session entry."""

    name: str
    arg: dict[str, Any] = field(default_factory=dict)
    status: Literal["start", "end"] = "start"
    result: str = ""
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Ask:
    """A question waiting on the owner (or already answered)."""

    id: str
    title: str = ""
    question: str = ""
    options: tuple[str, ...] = ()
    kind: Literal["question", "permission"] = "question"
    status: Literal["open", "answered"] = "open"
    answer: str = ""
    picked_index: int | None = None
    quote: str = ""
    facts: tuple[tuple[str, str], ...] = ()
    free_text_allowed: bool = True


@dataclass(frozen=True, slots=True)
class Signature:
    """A cryptographic or textual signature carried by an entry when a
    channel provides one (e.g. an owner-account post)."""

    value: str = ""
    kind: str = ""


@dataclass(frozen=True, slots=True)
class Session:
    """One conversation/worker session as the shell knows it (Decision 30:
    the shell knows only "sessions")."""

    id: str
    kind: str = "dm"  # dm | chat | job | worker
    title: str = ""
    agent_id: str = ""
    worker: str = ""
    place: Place = field(default_factory=lambda: Place(kind="web"))
    state: str = "idle"  # idle | run | wait | done
    state_text: str = ""
    parent_session_id: str = ""
    thing_id: str = ""
    last_seq: int = 0
    updated_at: str = ""


@dataclass(frozen=True, slots=True)
class SessionEntry:
    """One ordered row of a session's event log (the shell's raw record).

    ``seq`` is the per-session monotonic sequence; ``at`` is an ISO-8601
    timestamp. ``side_talk`` marks text that is not posted to the outside
    chat (private to the owner view).
    """

    id: str
    seq: int
    at: str
    speaker: ActorRef
    kind: SessionKind
    text: str = ""
    side_talk: bool = False
    tool: ToolCall | None = None
    ask_id: str = ""
    quote: str = ""
    mentions: tuple[str, ...] = ()
    signature: Signature | None = None


@dataclass(frozen=True, slots=True)
class TreeNode:
    """One node of a file tree (the shared ``TreeNode`` vocabulary name)."""

    name: str
    path: str
    is_dir: bool = False
    children: tuple[TreeNode, ...] = ()
    mark: Literal["new", "modified", "deleted", ""] = ""


@dataclass(frozen=True, slots=True)
class Thing:
    """The closure of work from one root cause through handoffs."""

    id: str
    title: str
    status: ThingStatus
    root_cause: str = ""
    session_ids: tuple[str, ...] = ()
    updated_at: str = ""


@dataclass(frozen=True, slots=True)
class ThingTrace:
    """Lanes and handoffs rendering a :class:`Thing`."""

    thing_id: str
    lanes: tuple[dict[str, Any], ...] = ()
    events: tuple[dict[str, Any], ...] = ()
    handoffs: tuple[dict[str, Any], ...] = ()
