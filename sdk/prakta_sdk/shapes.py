"""The data shapes a plugin hands the shell (Decision 27).

A view, an action's result and an opened file are all one of these; the shell
draws them and a plugin never ships code to the browser. They mirror
``schemas/events.schema.json`` ``$defs/Shape``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .vocab import TreeNode

#: The file-tree node shares the shell-facing ``TreeNode`` vocabulary name.
FileNode = TreeNode

ShapeType = Literal[
    "rows",
    "number",
    "markdown",
    "diff",
    "file_tree",
    "url",
    "facts",
    "metrics",
    "agenda",
    "form",
    "pages",
]
#: How a value stands: fine, waiting for someone, or broken.
Tone = Literal["", "good", "wait", "bad"]


@dataclass(frozen=True, slots=True)
class Button:
    """Starts one of the plugin's own actions with ``input`` filled in.

    ``label`` defaults to the action's title. An action that needs more input
    than given asks for the rest.
    """

    action: str
    input: dict[str, Any] = field(default_factory=dict)
    label: str = ""


@dataclass(frozen=True, slots=True)
class Row:
    """One row of a :class:`Rows` shape.

    ``text`` is the primary label; ``sub`` is the secondary line beneath it;
    ``aside`` is trailing text (status, value); ``href`` makes the row open a
    web address or a page of Prakta (``#/t/<task id>``). ``body`` is Markdown shown once the row is
    opened, with the row's ``actions`` beneath it.
    """

    text: str
    sub: str = ""
    aside: str = ""
    href: str = ""
    tone: Tone = ""
    body: str = ""
    actions: tuple[Button, ...] = ()


@dataclass(frozen=True, slots=True)
class Rows:
    rows: tuple[Row, ...] = ()
    type: Literal["rows"] = "rows"
    title: str = ""
    actions: tuple[Button, ...] = ()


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
    actions: tuple[Button, ...] = ()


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


@dataclass(frozen=True, slots=True)
class Fact:
    label: str
    value: str
    tone: Tone = ""
    href: str = ""


@dataclass(frozen=True, slots=True)
class Facts:
    """What is known about one thing, as label and value pairs."""

    items: tuple[Fact, ...] = ()
    title: str = ""
    actions: tuple[Button, ...] = ()
    type: Literal["facts"] = "facts"


@dataclass(frozen=True, slots=True)
class Metric:
    """One figure; ``value`` is already formatted, ``delta`` says how it moved."""

    label: str
    value: str
    delta: str = ""
    tone: Tone = ""


@dataclass(frozen=True, slots=True)
class Metrics:
    items: tuple[Metric, ...] = ()
    title: str = ""
    actions: tuple[Button, ...] = ()
    type: Literal["metrics"] = "metrics"


@dataclass(frozen=True, slots=True)
class AgendaItem:
    """``start`` and ``end`` are ISO-8601 with an offset; ``end`` may be empty."""

    start: str
    text: str
    end: str = ""
    sub: str = ""
    href: str = ""


@dataclass(frozen=True, slots=True)
class Agenda:
    items: tuple[AgendaItem, ...] = ()
    title: str = ""
    actions: tuple[Button, ...] = ()
    type: Literal["agenda"] = "agenda"


@dataclass(frozen=True, slots=True)
class Form:
    """Input the owner checks before ``action`` runs with it.

    The fields shown are the action's own ``input``; ``values`` fills them in.
    """

    action: str
    values: dict[str, Any] = field(default_factory=dict)
    title: str = ""
    type: Literal["form"] = "form"


@dataclass(frozen=True, slots=True)
class Spot:
    """A named place on a page that a comment can point at.

    ``x``, ``y``, ``width`` and ``height`` are fractions of the page. A page
    without an ``image`` is drawn from its spots: their ``text`` or ``image``
    at ``size`` (the text height as a fraction of the page height).
    """

    name: str
    x: float
    y: float
    width: float
    height: float
    text: str = ""
    image: str = ""
    size: float = 0.0
    bold: bool = False


@dataclass(frozen=True, slots=True)
class Page:
    """``image`` and a spot's image are files the opener wrote into
    :attr:`OpenedFile.work_dir`, named relative to it."""

    title: str = ""
    image: str = ""
    spots: tuple[Spot, ...] = ()


@dataclass(frozen=True, slots=True)
class Pages:
    """A paged document. ``ratio`` is a page's width over its height."""

    pages: tuple[Page, ...] = ()
    ratio: float = 16 / 9
    note: str = ""
    type: Literal["pages"] = "pages"


Shape = Rows | Number | Markdown | Diff | FileTree | Url | Facts | Metrics | Agenda | Form | Pages
