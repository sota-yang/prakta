"""Value types the noeta host hands to other blocks instead of noeta's own."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from noeta.agents.agent_files import AgentFile
from noeta.core.types import Usage


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """One agent as the agents block hands it over.

    ``file`` is the parsed ``SOUL.md`` with its noeta name already set to
    ``id``; the paths are where the agent's memory, skills and the shared
    ``USER.md`` live (the agents block owns the data-dir layout). ``recall``
    has a model pick the memories that bear on each message: for a Bot whose
    memory index no longer fits into its prompt.
    """

    id: str
    file: AgentFile
    memory_dir: Path
    skill_dirs: tuple[Path, ...]
    user_md: Path
    recall: bool = False


@dataclass(frozen=True, slots=True)
class Reach:
    """What each Bot may use, asked while the Bots are built and their tools
    listed: ``uses(agent id, plugin)`` and the names in ``skills_off(agent
    id)``."""

    uses: Callable[[str, str], bool]
    skills_off: Callable[[str], Collection[str]]


EVERYTHING = Reach(uses=lambda _agent, _plugin: True, skills_off=lambda _agent: ())


@dataclass(frozen=True, slots=True)
class TaskInfo:
    """A noeta task row."""

    task_id: str
    root_id: str
    agent: str
    status: str
    waiting_on: str | None
    end_status: str | None
    parent_id: str | None
    last_seq: int
    created_at: float
    updated_at: float
    inbox_read_seq: int = 0
    #: The process that has it: also while it waits, as long as a command of it
    #: runs in the background.
    owner: str | None = None


@dataclass(frozen=True, slots=True)
class TaskEvent:
    """One recorded event: ``type`` is the noeta event type and ``data`` the
    event as noeta's JSON wire form (``type`` included)."""

    task_id: str
    seq: int
    at: float
    type: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ContextPart:
    """One piece of what a model call was sent. ``kind`` is ``instructions``,
    ``tools``, ``memory``, ``skills``, ``messages`` (from people, Bots and
    Workers), ``replies`` (the Bot's own), ``results`` (of tools),
    ``summary``, ``files`` (read again after a summary) or ``notes`` (added by
    the runtime); ``name`` tells apart those of a kind, where they have one;
    ``tokens`` is an estimate."""

    kind: str
    name: str
    tokens: int
    text: str


@dataclass(frozen=True, slots=True)
class CallContext:
    """What a model call was sent, in order. ``window`` is the size of a
    request noeta plans for: an assumption unless ``window_known``."""

    model: str
    window: int
    window_known: bool
    parts: tuple[ContextPart, ...]


@dataclass(frozen=True, slots=True)
class PendingRequest:
    """An approval or question a task tree waits on a person for. Answer it
    with ``NoetaHost.answer(task_id, request_id, ...)`` on *this* task id,
    which is a sub-agent's when the request surfaced from one."""

    task_id: str
    request_id: str
    kind: str
    agent: str
    tool: str
    input: dict[str, Any]
    title: str
    prompt: str
    choices: tuple[dict[str, str], ...]
    detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TaskSummary:
    """A root task as a resume list shows it."""

    task_id: str
    agent: str
    status: str
    waiting_on: str | None
    end_status: str | None
    title: str
    prompt: str
    archived: bool
    updated_at: float


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """Tokens one model used in a task, over ``calls`` model calls."""

    uncached: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0
    reasoning: int = 0
    calls: int = 0

    @property
    def input(self) -> int:
        return self.uncached + self.cache_read + self.cache_write


@dataclass(frozen=True, slots=True)
class TaskUsage:
    """Model usage of a task (and its sub-agents when asked), by model."""

    task_id: str
    by_model: dict[str, ModelUsage] = field(default_factory=dict)

    @property
    def total(self) -> ModelUsage:
        out = ModelUsage()
        for use in self.by_model.values():
            out = ModelUsage(
                uncached=out.uncached + use.uncached,
                cache_read=out.cache_read + use.cache_read,
                cache_write=out.cache_write + use.cache_write,
                output=out.output + use.output,
                reasoning=out.reasoning + use.reasoning,
                calls=out.calls + use.calls,
            )
        return out


@dataclass(frozen=True, slots=True)
class TurnEnd:
    """A task's turn ended: it waits for input or the task ended.
    ``agent_id`` is the Prakta agent the task runs for."""

    task_id: str
    root_id: str
    agent_id: str
    ended: bool


@dataclass(frozen=True, slots=True)
class MemoryUse:
    """Files of a Bot's memory directory a task read or was handed
    (``how`` = ``used``), or changed (``written``)."""

    task_id: str
    root_id: str
    agent_id: str
    files: tuple[str, ...]
    how: Literal["used", "written"]
    at: float = 0.0


@dataclass(frozen=True, slots=True)
class ModelUse:
    """Tokens one model call of an agent task used, as it was recorded: a
    kept reply, a dropped one or a side call (``kind`` = ``reply`` or the
    core record's kind). ``agent_id`` is the Prakta agent the task runs for."""

    task_id: str
    root_id: str
    agent_id: str
    model: str
    kind: str
    usage: Usage
    at: float = 0.0


@dataclass(frozen=True, slots=True)
class ModelDelta:
    """One streamed fragment of a model reply; never stored, the recorded
    reply is the truth. ``kind`` is ``text`` or ``thinking``. ``call_seq``
    and ``attempt`` name the model call it belongs to: a fragment of a newer
    call, or of a retry, starts the shown text over."""

    kind: str
    text: str
    call_seq: int = 0
    attempt: int = 1
