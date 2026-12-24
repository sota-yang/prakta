"""What a plugin's code takes and returns for what its manifest declares.

Titles, inputs and places are declared in ``.noeta-plugin/plugin.json``; the
``run`` target of each declaration names an async function:

* a view:         ``async def pull_requests(ctx, target: ViewTarget) -> Shape``
* an action:      ``async def merge(ctx, input: dict) -> ActionResult | Shape | str``
* an opener:      ``async def deck(ctx, file: OpenedFile) -> Shape``
* a model source: ``async def relay(ctx) -> ModelSource``
* a setup check:  ``async def check(ctx) -> Check``

``ctx`` is the plugin's :class:`~prakta_sdk.PluginContext`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .machine import Machine
from .shapes import Shape

ViewPlace = Literal["home", "page", "side"]
ModelApi = Literal["anthropic", "openai_compat", "openai_responses"]


@dataclass(frozen=True, slots=True)
class ViewTarget:
    """What a view is shown for.

    ``home`` and ``page`` views get only ``place``. A ``side`` view is shown
    beside a conversation: ``bot_id`` and ``task_id`` name it. When it works
    on a branch, ``machine`` holds the worktree at ``path``, with ``branch``
    and the ``base`` it was cut from. When it is an outside chat, ``channel``,
    ``chat_id`` and ``person_id`` name who the Bot is talking to.
    """

    place: ViewPlace = "side"
    bot_id: str = ""
    task_id: str = ""
    machine: Machine | None = None
    path: str = ""
    branch: str = ""
    base: str = ""
    channel: str = ""
    chat_id: str = ""
    person_id: str = ""


@dataclass(frozen=True, slots=True)
class ActionResult:
    """``text`` is what the Bot reads and the owner sees; ``shape`` is drawn
    beneath it."""

    text: str = ""
    shape: Shape | None = None


@dataclass(frozen=True, slots=True)
class OpenedFile:
    """A file handed to an opener: ``path`` on the server and its original
    ``name``. ``work_dir`` is a directory for what the opener derives from
    this version of the file; it is kept, so work already done can be
    reused."""

    path: str
    name: str
    work_dir: str


@dataclass(frozen=True, slots=True)
class SourceModel:
    """One model of a source. ``id`` is what the upstream is asked for."""

    id: str
    title: str = ""
    context_window: int = 0


@dataclass(frozen=True, slots=True)
class ModelSource:
    """Where models are reached and which there are."""

    api: ModelApi
    base_url: str
    api_key: str = ""
    models: tuple[SourceModel, ...] = ()
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConnectedModel:
    """A model the owner connected. ``id`` is its name in Prakta, ``name``
    what the upstream at ``base_url`` is asked for."""

    id: str
    name: str
    api: ModelApi
    base_url: str
    api_key: str = field(default="", repr=False)
    title: str = ""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Check:
    """Whether a plugin works as it is set up now. ``text`` tells the owner
    what was found or what is in the way, ``account`` who it is signed in as."""

    ok: bool
    text: str = ""
    account: str = ""


class Job:
    """A scheduled job (a plugin contribution to the schedule block)."""

    name: str = ""
    title: str = ""
    #: Default cron expression; the owner may change it later.
    default_schedule: str = ""

    async def run(self, ctx: Any) -> None:
        """Run one execution. Exceptions are recorded by the schedule block."""
        raise NotImplementedError
