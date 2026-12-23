"""What the plugins block hands other blocks about a plugin's parts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import prakta_sdk
from prakta_sdk.codec import SHAPE_CLASSES

_SHAPES = tuple(SHAPE_CLASSES.values())


@dataclass(frozen=True, slots=True)
class PluginJob:
    """An active job contribution, for the schedules block."""

    plugin: str
    name: str
    title: str
    default_schedule: str
    job: prakta_sdk.Job


@dataclass(frozen=True, slots=True)
class PluginWorker:
    plugin: str
    name: str
    worker: prakta_sdk.Worker


@dataclass(frozen=True, slots=True)
class PluginChannel:
    """An active channel contribution: ``channel`` is a ``prakta_sdk.Channel``
    (or a plain noeta Channel) instance."""

    plugin: str
    name: str
    channel: Any


@dataclass(frozen=True, slots=True)
class PluginAction:
    """A declared action of an active plugin. ``ask`` is the manifest's
    default; a Bot's own grant wins over it."""

    id: str
    plugin: str
    name: str
    title: str
    description: str
    icon: str
    input: tuple[dict[str, Any], ...] = ()
    by: tuple[str, ...] = ("owner", "bot")
    ask: bool = False
    audience: str = "owner"


@dataclass(frozen=True, slots=True)
class PluginEvent:
    """One occurrence a plugin reported, handed to the listeners once."""

    plugin: str
    event: str
    key: str
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PluginModels:
    """One model source of an active plugin; ``error`` says why it has none."""

    plugin: str
    name: str
    title: str
    icon: str = ""
    source: prakta_sdk.ModelSource | None = None
    error: str = ""


class ActionFailed(RuntimeError):
    """A plugin's action raised; the message is safe to show."""


def shape_json(value: Any) -> Any:
    """What a view or an opener returned, as JSON; ``TypeError`` for anything
    that is no shape."""
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not a prakta_sdk shape")
    return prakta_sdk.to_json(value)


def action_result(value: Any) -> tuple[str, Any]:
    """What an action returned as (text, shape JSON)."""
    if isinstance(value, prakta_sdk.ActionResult):
        return value.text, None if value.shape is None else shape_json(value.shape)
    if value is None or isinstance(value, str):
        return value or "", None
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not text, a shape or an ActionResult")
    return "", shape_json(value)
