"""The six unified worker events (Decision 16).

Every worker engine (Claude Code, Codex, noeta) maps its native stream onto
these frozen dataclasses. They round-trip through
``schemas/events.schema.json`` (``$defs/WorkerEvent``); see
:mod:`prakta_sdk.codec`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .vocab import ActorRef

EventKind = Literal["said", "thought", "tool", "asked", "usage", "ended"]
ToolPhase = Literal["start", "end"]
AskKind = Literal["question", "permission"]
EndedFailure = Literal["auth_expired", "quota", "interrupted", "error"]


@dataclass(frozen=True, slots=True)
class Said:
    """Visible assistant text."""

    text: str
    #: True for a live partial (streaming delta); the final text is False.
    partial: bool = False


@dataclass(frozen=True, slots=True)
class Thought:
    """Reasoning text, when the engine exposes it."""

    text: str
    partial: bool = False


@dataclass(frozen=True, slots=True)
class Tool:
    """A tool invocation lifecycle. ``start`` carries ``name``/``arg``; the
    matching ``end`` carries ``result``/``is_error`` (and may repeat name/arg)."""

    phase: ToolPhase
    name: str = ""
    arg: dict[str, Any] = field(default_factory=dict)
    result: str = ""
    is_error: bool = False
    #: Engine-side call id, used to pair start with end.
    call_id: str = ""


@dataclass(frozen=True, slots=True)
class AskOption:
    label: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class AskQuestion:
    question: str
    options: tuple[AskOption, ...] = ()
    multi_select: bool = False
    header: str = ""
    id: str = ""


@dataclass(frozen=True, slots=True)
class Asked:
    """A question or permission request awaiting the owner.

    ``ask_id`` is the engine/host correlation id used with
    :meth:`Run.answer`. ``kind="permission"`` has no questions and is a
    yes/no gate (``options`` may still name the offered choices).
    """

    ask_id: str
    kind: AskKind = "question"
    questions: tuple[AskQuestion, ...] = ()
    title: str = ""
    tool_name: str = ""
    arg: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Usage:
    """Token accounting for one model call or the run so far."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    model: str = ""
    #: True when these are cumulative session totals rather than one call.
    cumulative: bool = False


@dataclass(frozen=True, slots=True)
class QuotaReset:
    """When a quota failure resets, as an ISO-8601 timestamp (empty if unknown)."""

    resets_at: str = ""


@dataclass(frozen=True, slots=True)
class Ended:
    """The run has finished. ``failure`` is None on success."""

    final_text: str = ""
    failure: EndedFailure | None = None
    message: str = ""
    exit_code: int = 0
    quota: QuotaReset | None = None


#: The union of the six events, tagged by their ``type`` field on the wire.
WorkerEvent = Said | Thought | Tool | Asked | Usage | Ended

#: Serialisation tag for each event class, matching the schema discriminator.
EVENT_TYPES: dict[type, str] = {
    Said: "said",
    Thought: "thought",
    Tool: "tool",
    Asked: "asked",
    Usage: "usage",
    Ended: "ended",
}


def event_type(event: WorkerEvent) -> str:
    return EVENT_TYPES[type(event)]


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    """A worker event as stored/logged: ordering plus the speaker and run.

    The payload is one of :data:`WorkerEvent`. ``seq`` is per run.
    """

    run_id: str
    seq: int
    at: str
    event: WorkerEvent
    speaker: ActorRef | None = None
