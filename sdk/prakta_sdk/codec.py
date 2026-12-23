"""JSON codecs for the SDK value types.

Frozen/slots dataclasses are serialised with their declared fields plus a
``type`` discriminator for unions. The output is validated against
``schemas/events.schema.json`` by the contract tests; this module stays
dependency-free so plugins may import it without extra packages.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from typing import Any, get_args, get_origin

from . import events as ev
from . import shapes as sh

#: Discriminator value -> event class.
EVENT_CLASSES: dict[str, type] = {
    "said": ev.Said,
    "thought": ev.Thought,
    "tool": ev.Tool,
    "asked": ev.Asked,
    "usage": ev.Usage,
    "ended": ev.Ended,
}

#: Discriminator value -> shape class.
SHAPE_CLASSES: dict[str, type] = {
    "rows": sh.Rows,
    "number": sh.Number,
    "markdown": sh.Markdown,
    "diff": sh.Diff,
    "file_tree": sh.FileTree,
    "url": sh.Url,
    "facts": sh.Facts,
    "metrics": sh.Metrics,
    "agenda": sh.Agenda,
    "form": sh.Form,
    "pages": sh.Pages,
}


def _is_dataclass(obj: Any) -> bool:
    return dataclasses.is_dataclass(obj) and not isinstance(obj, type)


def to_json(obj: Any) -> Any:
    """Recursively convert SDK dataclasses/tuples to JSON-safe values.

    Union payloads (events/shapes) gain a ``type`` discriminator.
    """
    if _is_dataclass(obj):
        data: dict[str, Any] = {}
        for f in dataclasses.fields(obj):
            data[f.name] = to_json(getattr(obj, f.name))
        kind = _discriminator(obj)
        if kind:
            data["type"] = kind
        return data
    if isinstance(obj, dict):
        return {k: to_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_json(v) for v in obj]
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    raise TypeError(f"cannot encode {type(obj)!r}")


def _discriminator(obj: Any) -> str | None:
    for tag, cls in EVENT_CLASSES.items():
        if isinstance(obj, cls):
            return tag
    for tag, cls in SHAPE_CLASSES.items():
        if isinstance(obj, cls):
            return tag
    return None


def from_json(data: Any, hint: Any) -> Any:
    """Build a dataclass tree from JSON data following ``hint``."""
    origin = get_origin(hint)
    if origin is typing.Union or origin is types.UnionType:
        args = get_args(hint)
        if data is None and type(None) in args:
            return None
        if isinstance(data, dict) and "type" in data:
            target = _class_for_discriminator(data["type"], args)
            if target is not None:
                return from_json(data, target)
        for candidate in args:
            if candidate is type(None):
                continue
            try:
                return from_json(data, candidate)
            except (TypeError, KeyError, ValueError):
                continue
        return data
    if origin in (list,):
        item = get_args(hint)[0] if get_args(hint) else Any
        return [from_json(v, item) for v in data]
    if origin is tuple:
        args = get_args(hint)
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(from_json(v, args[0]) for v in data)
        return tuple(from_json(v, a) for v, a in zip(data, args, strict=False))
    if origin is dict:
        args = get_args(hint)
        kt = args[0] if len(args) >= 1 else str
        vt = args[1] if len(args) >= 2 else Any
        return {from_json(k, kt): from_json(v, vt) for k, v in data.items()}
    if hint is Any or hint is object:
        return data
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        return _dataclass_from_json(data, hint)
    return data


def _dataclass_from_json(data: dict[str, Any], cls: type) -> Any:
    hints = typing.get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        if f.name not in data:
            continue
        kwargs[f.name] = from_json(data[f.name], hints.get(f.name, Any))
    return cls(**kwargs)


def _class_for_discriminator(tag: str, candidates: tuple[Any, ...]) -> type | None:
    for table in (EVENT_CLASSES, SHAPE_CLASSES):
        cls = table.get(tag)
        if cls is not None and (not candidates or cls in candidates):
            return cls
    return None


def event_from_json(data: dict[str, Any]) -> ev.WorkerEvent:
    tag = data.get("type")
    cls = EVENT_CLASSES.get(tag or "")
    if cls is None:
        raise ValueError(f"unknown worker event type {tag!r}")
    return _dataclass_from_json(data, cls)


def shape_from_json(data: dict[str, Any]) -> sh.Shape:
    tag = data.get("type")
    cls = SHAPE_CLASSES.get(tag or "")
    if cls is None:
        raise ValueError(f"unknown shape type {tag!r}")
    return _dataclass_from_json(data, cls)
