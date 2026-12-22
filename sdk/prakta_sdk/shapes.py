"""Card and panel data shapes (Decision 27).

Plugins return data only; the shell renders these six shapes. They mirror
``schemas/events.schema.json`` ``$defs/Shape``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .machine import Machine
from .vocab import TreeNode

#: The file-tree node shares the shell-facing ``TreeNode`` vocabulary name.
FileNode = TreeNode

ShapeType = Literal["rows", "number", "markdown", "diff", "file_tree", "url"]
PanelTargetKind = Literal["branch", "agent"]


@dataclass(frozen=True, slots=True)
class Row:
    """One row of a :class:`Rows` shape.

    ``text`` is the primary label; ``sub`` is the secondary line beneath it;
    ``aside`` is trailing text (status, value); ``href`` makes the row open a
    Prakta route or external URL.
    """

    text: str
    sub: str = ""
    aside: str = ""
    href: str = ""


@dataclass(frozen=True, slots=True)
class Rows:
    rows: tuple[Row, ...] = ()
    type: Literal["rows"] = "rows"
    title: str = ""


@dataclass(frozen=True, slots=True)
class Number:
    value: float | int
    label: str = ""
    delta: str = ""
    type: Literal["number"] = "number"


@dataclass(frozen=True, slots=True)
class Markdown:
    text: str
    type: Literal["markdown"] = "markdown"


@dataclass(frozen=True, slots=True)
class DiffFile:
    path: str
    old_path: str = ""
    additions: int = 0
    deletions: int = 0
    patch: str = ""


@dataclass(frozen=True, slots=True)
class Diff:
    files: tuple[DiffFile, ...] = ()
    type: Literal["diff"] = "diff"
    base: str = ""
    head: str = ""


@dataclass(frozen=True, slots=True)
class FileTree:
    root: str = ""
    nodes: tuple[FileNode, ...] = ()
    type: Literal["file_tree"] = "file_tree"


@dataclass(frozen=True, slots=True)
class Url:
    url: str
    title: str = ""
    type: Literal["url"] = "url"


Shape = Rows | Number | Markdown | Diff | FileTree | Url


@dataclass(frozen=True, slots=True)
class PanelTarget:
    """What a panel is shown for: the kind plus the owning id (branch id or
    agent id).

    For a branch the caller fills ``machine`` (where the worktree is),
    ``path`` (the worktree on that machine), ``branch`` and ``base`` (the
    branch it was cut from).
    """

    kind: PanelTargetKind
    id: str
    extra: dict[str, Any] = field(default_factory=dict)
    machine: Machine | None = None
    path: str = ""
    branch: str = ""
    base: str = ""


class Card:
    """An overview card. Subclass and implement :meth:`data`."""

    #: Stable card id, also the entry point name.
    name: str = ""
    title: str = ""
    #: A shell icon name (the prototype's icon set); empty for the default.
    icon: str = ""

    async def data(self, ctx: Any) -> Shape:
        """Return the card's current shape given :class:`PluginContext`."""
        raise NotImplementedError


class Panel:
    """A side panel for a branch or an agent."""

    name: str = ""
    title: str = ""
    icon: str = ""
    #: The single target kind this panel applies to.
    applies_to: PanelTargetKind = "branch"

    async def data(self, ctx: Any, target: PanelTarget) -> Shape:
        """Return the panel shape for ``target``."""
        raise NotImplementedError


class Job:
    """A scheduled job (a plugin contribution to the schedule block)."""

    name: str = ""
    title: str = ""
    #: Default cron expression; the owner may change it later.
    default_schedule: str = ""

    async def run(self, ctx: Any) -> None:
        """Run one execution. Exceptions are recorded by the schedule block."""
        raise NotImplementedError
