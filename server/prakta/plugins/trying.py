"""Starting a plugin folder, checking it and running one of its parts outside
the server, for whoever is writing it."""

from __future__ import annotations

import json
import logging
import tempfile
import traceback
from collections.abc import Mapping
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema.exceptions import best_match

import prakta_sdk

from . import manifest as mf
from .discovery import NAME, Found, from_directory
from .loading import Loaded, LoadError, Made, load, unload
from .parts import action_result, shape_json, starters
from .settings import InvalidSettings, check_input, resolve, split

_STARTER = resources.files(__package__).joinpath("starter")

#: What :func:`try_part` runs: the word the author types -> the declared kind.
PARTS = {"view": "views", "action": "actions", "opener": "openers", "models": "models"}


class PluginProblem(Exception):
    """The folder is no plugin, or the part did not run; the message says why."""


def new_folder(plugins_dir: Path, name: str, title: str = "") -> Path:
    """``plugins_dir/name`` with a small plugin that works, to be changed into
    what it should be."""
    if not NAME.match(name):
        raise PluginProblem(f"{name!r}: use lower case letters, digits, - and _")
    folder = plugins_dir / name
    if folder.exists():
        raise PluginProblem(f"{folder} is already there")
    # Named after the plugin: all plugins share one set of module names.
    module = f"{name.replace('-', '_')}_parts"
    said = json.dumps(title or name, ensure_ascii=False)[1:-1]
    manifest = _STARTER.joinpath("plugin.json").read_text("utf-8")
    for word, value in (("NAME", name), ("TITLE", said), ("MODULE", module)):
        manifest = manifest.replace(word, value)
    (folder / mf.MANIFEST).parent.mkdir(parents=True)
    (folder / mf.MANIFEST).write_text(manifest, "utf-8")
    code = _STARTER.joinpath("parts.py").read_text("utf-8")
    (folder / f"{module}.py").write_text(code, "utf-8")
    return folder


class _NoSecrets:
    """As before the owner filled any in."""

    async def get(self, key: str) -> str:
        return ""

    async def require(self, key: str) -> str:
        raise KeyError(f"secret {key!r} is only there once the owner has filled it in")


def _read(folder: Path) -> Found:
    folder = folder.resolve()
    found = next((f for f in from_directory(folder.parent) if f.root == folder), None)
    if found is None:
        raise PluginProblem(f"{folder} is not a plugin folder")
    return found


def _context(found: Found, data_dir: str, settings: Mapping[str, Any]) -> prakta_sdk.PluginContext:
    async def report(event: str, key: str, text: str, data: Mapping[str, Any]) -> None:
        print(f"reported {event} ({key}): {text} {json.dumps(dict(data), ensure_ascii=False)}")

    return prakta_sdk.PluginContext(
        name=found.name,
        settings=resolve(found.manifest, settings),
        secrets=_NoSecrets(),
        data_dir=data_dir,
        log=logging.getLogger(f"prakta.plugin.{found.name}"),
        reporter=report,
    )


def _load(found: Found, context: prakta_sdk.PluginContext) -> Loaded:
    try:
        return load(found, Made(context=context, data_dir=Path(context.data_dir)))
    except LoadError as exc:
        raise PluginProblem(str(exc)) from exc


def check_folder(folder: Path) -> list[str]:
    """What keeps the plugin in ``folder`` from loading; empty when it loads.
    Its code is imported into this process."""
    try:
        found = _read(folder)
        if found.problems:
            return list(found.problems)
        with tempfile.TemporaryDirectory() as data_dir:
            unload(_load(found, _context(found, data_dir, {})))
    except PluginProblem as exc:
        return [str(exc)]
    return []


async def try_part(
    folder: Path,
    part: str,
    name: str,
    *,
    values: Mapping[str, Any],
    settings: Mapping[str, Any],
    file: Path | None = None,
) -> Any:
    """Run one declared part and return what it gives as JSON.

    It runs with the manifest's defaults under ``settings``, an empty data
    dir, no machine and no secrets."""
    found = _read(folder)
    if found.problems:
        raise PluginProblem("; ".join(found.problems))
    kind = PARTS[part]
    entry = next((e for e in mf.entries(found.manifest, kind) if e["name"] == name), None)
    if entry is None:
        raise PluginProblem(f"the manifest declares no {part} {name!r}")
    chosen, _ = split(found.manifest, settings)
    with tempfile.TemporaryDirectory() as data_dir:
        context = _context(found, data_dir, chosen)
        loaded = _load(found, context)
        run = loaded.get(kind)[name]
        try:
            if kind == "actions":
                text, shape = action_result(
                    await run(context, check_input(entry.get("input") or (), values))
                )
                return {"text": text, "shape": _checked(shape, found.manifest)}
            if kind == "models":
                source = await run(context)
                if not isinstance(source, prakta_sdk.ModelSource):
                    raise TypeError(f"returned {type(source).__name__}, not a ModelSource")
                return [m.id for m in source.models]
            if kind == "openers":
                if file is None:
                    raise PluginProblem("an opener needs the file to open")
                opened = prakta_sdk.OpenedFile(
                    path=str(file.resolve()), name=file.name, work_dir=data_dir
                )
                return _checked(shape_json(await run(context, opened)), found.manifest)
            place: Any = (entry.get("places") or ["page"])[0]
            shape = shape_json(await run(context, prakta_sdk.ViewTarget(place=place)))
            return _checked(shape, found.manifest)
        except (PluginProblem, InvalidSettings):
            raise
        except Exception as exc:
            raise PluginProblem("".join(traceback.format_exception(exc)).strip()) from exc
        finally:
            unload(loaded)


@cache
def _shape_schema() -> jsonschema.Draft202012Validator:
    path = Path(__file__).resolve().parents[3] / "schemas" / "events.schema.json"
    schema = json.loads(path.read_text("utf-8"))
    return jsonschema.Draft202012Validator({"$ref": "#/$defs/Shape", "$defs": schema["$defs"]})


def _checked(shape: Any, manifest: dict[str, Any]) -> Any:
    if shape is None:
        return None
    problem = best_match(_shape_schema().iter_errors(shape))
    if problem is not None:
        where = "/".join(str(p) for p in problem.absolute_path) or "the shape"
        raise PluginProblem(f"{where}: {problem.message}")
    declared = {entry["name"] for entry in mf.entries(manifest, "actions")}
    for starter in starters(shape):
        if starter["action"] not in declared:
            raise PluginProblem(f"the manifest declares no action {starter['action']!r}")
    return shape
