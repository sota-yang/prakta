"""Value types of the agents block."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

#: Who may author a change: the owner, or an agent by its id.
OWNER = "owner"


class InvalidAgentFile(ValueError):
    """A write that would leave an agent file unusable; nothing was written
    and the last good version stays live."""


class RevertConflict(ValueError):
    """A commit's change cannot be undone on the file as it is now."""


class AgentExists(ValueError):
    """An agent with that id is already there."""


@dataclass(frozen=True, slots=True)
class AgentInfo:
    """An agent as Prakta reads its ``SOUL.md`` (Decision 8). ``model`` and
    ``effort`` are ``None`` when the file names none (the defaults apply)."""

    id: str
    name: str
    description: str
    color: str | None
    icon: str | None
    model: str | None
    effort: str | None
    machine: str | None
    mcp_servers: tuple[str, ...]
    skills: tuple[str, ...]
    is_owner_assistant: bool
    path: str
    #: Takes no new work: no message of others, no schedule, no event.
    paused: bool = False
    #: Only its conversations are left.
    deleted: bool = False


@dataclass(frozen=True, slots=True)
class SoulFile:
    """One ``SOUL.md``: the raw text and its parts. ``frontmatter`` holds the
    display name, description, model and every other field as written."""

    agent_id: str
    path: str
    raw: str
    frontmatter_raw: str
    frontmatter: dict[str, Any]
    body: str


@dataclass(frozen=True, slots=True)
class FileCommit:
    """One commit of the data-dir repository. ``author`` is ``owner`` or an
    agent id."""

    id: str
    short_id: str
    at: datetime
    author: str
    message: str
    files: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TreeNode:
    """A file or directory under the data dir; ``path`` is relative to it."""

    name: str
    path: str
    type: str
    children: tuple[TreeNode, ...] = ()


@dataclass(frozen=True, slots=True)
class Rejected:
    """A change an agent made on disk that :meth:`Agents.sync` refused and
    put back (the last good version, or nothing for a new file)."""

    path: str
    error: str


@dataclass(frozen=True, slots=True)
class SyncResult:
    commit: FileCommit | None
    rejected: tuple[Rejected, ...] = field(default=())
