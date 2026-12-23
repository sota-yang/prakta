"""What the plugins block hands other blocks about a plugin's parts."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, cast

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


class ViewFailed(RuntimeError):
    """A plugin did not say what to draw; the message is its own, without secrets."""


class ActionFailed(RuntimeError):
    """A plugin's action raised; the message is safe to show."""


def starters(shape: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """What starts an action in a shape's JSON: its buttons, or a form itself."""
    if shape["type"] == "form":
        yield cast(dict[str, Any], shape)
    for holder in (shape, *shape.get("rows", ())):
        yield from holder.get("actions", ())


def shape_json(value: Any, plugin: str = "") -> Any:
    """What a view or an opener returned, as JSON; ``TypeError`` for anything
    that is no shape. A plugin names its own actions; with ``plugin`` they get
    the ids the API takes."""
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not a prakta_sdk shape")
    shape = prakta_sdk.to_json(value)
    if plugin:
        for starter in starters(shape):
            starter["action"] = f"{plugin}.{starter['action']}"
    return shape


def action_result(value: Any, plugin: str = "") -> tuple[str, Any]:
    """What an action returned as (text, shape JSON); ``plugin`` as in
    :func:`shape_json`."""
    if isinstance(value, prakta_sdk.ActionResult):
        return value.text, None if value.shape is None else shape_json(value.shape, plugin)
    if value is None or isinstance(value, str):
        return value or "", None
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not text, a shape or an ActionResult")
    return "", shape_json(value, plugin)
