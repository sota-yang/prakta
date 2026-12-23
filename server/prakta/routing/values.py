"""Value types the routing block hands to other blocks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CauseKind = Literal[
    "channel_message",
    "owner",
    "worker_session",
    "ask_answer",
    "agent_message",
    "schedule",
    "task",
]
WakeMode = Literal["at", "all"]

#: The assistant every unbound owner message goes to (Decision 14).
FALLBACK_AGENT = "main"
#: Hops an agent-to-agent exchange may take before "tell" is refused.
MAX_AGENT_HOPS = 4
#: Group background messages delivered with a wake, at most.
BACKGROUND_CAP = 20
#: The line ending every message sent from the owner's own account.
OWNER_ACCOUNT_SIGNATURE = "Prakta 代发"


@dataclass(frozen=True, slots=True)
class Cause:
    """Why a message is put into a conversation; recorded as its turn cause
    (Decision 22). ``ref`` names the source: a worker session id, an ask id,
    a schedule id, a conversation id or a ``<channel>:<chat>:<message>``."""

    kind: CauseKind
    ref: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Delivery:
    """One message Prakta put into a conversation's noeta inbox."""

    id: int
    conversation_id: str
    task_id: str
    inbox_seq: int
    cause_kind: str
    ref: str
    mid_turn: bool
    text: str
