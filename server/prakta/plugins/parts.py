"""What the plugins block hands other blocks about a plugin's parts."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, cast, get_args

import jsonschema
from jsonschema.exceptions import best_match

import prakta_sdk
from prakta_sdk.codec import SHAPE_CLASSES
from prakta_sdk.contributions import ModelApi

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
    """One model source of an active plugin; ``error`` says why it has none.
    ``given`` changes with the settings and secrets it was asked with."""

    plugin: str
    name: str
    title: str
    icon: str = ""
    given: str = ""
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


@cache
def _schema_of(shape: str) -> jsonschema.Draft202012Validator:
    # Runs from a source checkout: server/prakta/plugins/ -> repo root.
    path = Path(__file__).resolve().parents[3] / "schemas" / "events.schema.json"
    defs = json.loads(path.read_text("utf-8"))["$defs"]
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/{shape}", "$defs": defs})


def shape_json(value: Any, plugin: str = "") -> Any:
    """What a view or an opener returned, as JSON; ``TypeError`` for anything
    that is no shape, ``ValueError`` for one the shell cannot draw. A plugin
    names its own actions; with ``plugin`` they get the ids the API takes."""
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not a prakta_sdk shape")
    shape = prakta_sdk.to_json(value)
    json.dumps(shape, allow_nan=False)
    problem = best_match(_schema_of(type(value).__name__).iter_errors(shape))
    if problem is not None:
        where = "/".join(str(p) for p in problem.absolute_path) or type(value).__name__
        raise ValueError(f"{where}: {problem.message}"[:400])
    if plugin:
        for starter in starters(shape):
            starter["action"] = f"{plugin}.{starter['action']}"
    return shape


def said(value: Any) -> str:
    """The text in what an action returned."""
    text = value.text if isinstance(value, prakta_sdk.ActionResult) else value
    return text if isinstance(text, str) else ""


def result_shape(value: Any, plugin: str = "") -> Any:
    """The shape in what an action returned, as JSON; ``plugin`` and what is
    raised as in :func:`shape_json`."""
    if value is None or isinstance(value, str):
        return None
    if isinstance(value, prakta_sdk.ActionResult):
        if not isinstance(value.text, str):
            raise TypeError(f"the text of its ActionResult is {type(value.text).__name__}")
        return None if value.shape is None else shape_json(value.shape, plugin)
    if not isinstance(value, _SHAPES):
        raise TypeError(f"returned {type(value).__name__}, not text, a shape or an ActionResult")
    return shape_json(value, plugin)


def checked_source(source: Any) -> prakta_sdk.ModelSource:
    """``source`` once every part of it is what the contract says; a plugin's
    mistake must not reach the model list."""
    if not isinstance(source, prakta_sdk.ModelSource):
        raise TypeError(f"returned {type(source).__name__}, not a ModelSource")
    if source.api not in get_args(ModelApi):
        raise ValueError(f"unknown api {source.api!r}")
    if not isinstance(source.base_url, str) or not isinstance(source.api_key, str):
        raise TypeError("base_url and api_key must be text")
    if not all(isinstance(part, str) for pair in dict(source.headers).items() for part in pair):
        raise TypeError("headers must be text")
    if not isinstance(source.models, tuple | list):
        raise TypeError("models must be a tuple")
    for model in source.models:
        if not isinstance(model, prakta_sdk.SourceModel):
            raise TypeError(f"models holds a {type(model).__name__}, not a SourceModel")
        if not isinstance(model.id, str) or not model.id or not isinstance(model.title, str):
            raise TypeError("a model needs a text id and a text title")
        if not isinstance(model.context_window, int):
            raise TypeError(f"the context window of {model.id} is no number")
    return source
