"""Finding plugins: entry points of installed packages and plugin
directories under the data dir (Decisions 25, 29). Nothing is imported here."""

from __future__ import annotations

import importlib.util
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any, Literal

from . import manifest as mf

EntryPointSource = Callable[[str], Iterable[EntryPoint]]

log = logging.getLogger("prakta.plugins")

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@dataclass(frozen=True, slots=True)
class Contribution:
    """One thing a plugin brings: ``target`` is ``module:attr``; ``name`` is
    the entry point's name, or empty for a directory plugin (the loaded
    object's ``name`` then)."""

    kind: str
    target: str
    name: str = ""
    entry_point: EntryPoint | None = None


@dataclass(frozen=True, slots=True)
class Found:
    """A discovered plugin before loading. ``root`` holds the manifest; for
    a directory plugin it is also the import root put on ``sys.path``."""

    name: str
    source: Literal["entrypoint", "local"]
    root: Path | None
    manifest: dict[str, Any]
    contributions: tuple[Contribution, ...] = ()
    problems: tuple[str, ...] = ()
    distribution: str = ""
    version: str = ""
    extra_brings: dict[str, list[str]] = field(default_factory=dict)

    def brings(self) -> dict[str, list[str]]:
        """Kind -> contribution names (targets for unloaded directory ones)."""
        out: dict[str, list[str]] = {}
        for item in self.contributions:
            out.setdefault(item.kind, []).append(item.name or item.target)
        for kind, names in self.extra_brings.items():
            out.setdefault(kind, []).extend(names)
        return out


def _package_dir(module: str) -> Path | None:
    """The directory of the top-level package holding ``module``, found
    without importing it."""
    top = module.split(".", 1)[0]
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return None
    origin = spec.origin if spec is not None else None
    if not origin or Path(origin).name != "__init__.py":
        return None
    return Path(origin).parent


def _manifest_roots(package: Path) -> list[Path]:
    # noeta keeps the manifest beside the code; a workspace package keeps it
    # at the distribution root, one level up.
    roots = [package]
    if package.parent.name not in {"site-packages", "dist-packages"}:
        roots.append(package.parent)
    return roots


def _dist_name(ep: EntryPoint) -> str:
    return ep.dist.name if ep.dist is not None else f"entry point {ep.value}"


def from_entry_points(select: EntryPointSource) -> list[Found]:
    """Every installed distribution bringing a Prakta kind, or a noeta
    channel/extension with a manifest that declares ``api``."""
    by_dist: dict[str, list[tuple[str, EntryPoint]]] = {}
    for group, kind in mf.GROUPS.items():
        for ep in select(group):
            by_dist.setdefault(_dist_name(ep), []).append((kind, ep))
    found: list[Found] = []
    for dist, eps in sorted(by_dist.items()):
        packages = [p for p in (_package_dir(ep.module) for _, ep in eps) if p is not None]
        manifest: dict[str, Any] | None = None
        root: Path | None = None
        for candidate in (r for p in dict.fromkeys(packages) for r in _manifest_roots(p)):
            manifest, _ = mf.read(candidate)
            if manifest is not None:
                root = candidate
                break
        if not any(kind in mf.PRAKTA_KINDS for kind, _ in eps) and (
            manifest is None or "api" not in manifest
        ):
            continue  # a noeta plugin package, configured through noeta
        problems: list[str] = []
        if manifest is None:
            where = packages[0] if packages else dist
            problems.append(f"no {mf.MANIFEST} beside the package code ({where})")
            name = re.sub(r"[^a-z0-9_-]+", "-", dist.lower()).strip("-")
            manifest = {}
        else:
            problems += mf.problems(manifest)
            name = str(manifest.get("name") or dist)
        first = eps[0][1].dist
        found.append(
            Found(
                name=name,
                source="entrypoint",
                root=root or (packages[0] if packages else None),
                manifest=manifest,
                contributions=(
                    *(
                        Contribution(kind=kind, target=ep.value, name=ep.name, entry_point=ep)
                        for kind, ep in eps
                        if kind
                    ),
                    *_declared(manifest),
                ),
                problems=tuple(problems),
                distribution=dist,
                version=first.version if first is not None else "",
                extra_brings=_other_parts(manifest),
            )
        )
    return found


def _declared(manifest: dict[str, Any]) -> list[Contribution]:
    return [
        Contribution(kind=kind, target=str(entry.get("run") or ""), name=entry["name"])
        for kind in mf.DECLARED
        for entry in mf.entries(manifest, kind)
        if mf.TARGET.match(str(entry.get("run") or ""))
    ]


def _bare_channel_target(directory_name: str) -> str:
    package = f"prakta_plugin_{directory_name}"
    class_name = "".join(part.capitalize() for part in directory_name.split("_")) + "Channel"
    return f"{package}:{class_name}"


def _other_parts(manifest: dict[str, Any]) -> dict[str, list[str]]:
    """Manifest ``brings`` entries Prakta does not load itself (skills,
    agents, commands, mcp): listed on the plugin page only."""
    brings = manifest.get("brings")
    if not isinstance(brings, dict):
        return {}
    return {
        kind: [str(v) for v in values]
        for kind, values in brings.items()
        if kind not in mf.KINDS and kind not in mf.DECLARED and isinstance(values, list)
    }


def from_directory(plugins_dir: Path) -> list[Found]:
    """Every ``plugins/<name>/`` directory (market installs and copies)."""
    if not plugins_dir.is_dir():
        return []
    found: list[Found] = []
    for child in sorted(plugins_dir.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        data, missing = mf.read(child)
        problems: list[str] = []
        contributions: list[Contribution] = []
        if data is None:
            problems.append(missing)
            data = {}
        else:
            problems += mf.problems(data)
            declared = data.get("name")
            if isinstance(declared, str) and declared != child.name:
                problems.append(
                    f"name: the manifest says {declared!r} but the directory is {child.name!r}"
                )
            brings = data.get("brings")
            for kind in mf.KINDS:
                values = brings.get(kind, []) if isinstance(brings, dict) else []
                for target in values if isinstance(values, list) else []:
                    if not isinstance(target, str):
                        continue
                    if mf.TARGET.match(target):
                        contributions.append(Contribution(kind=kind, target=target))
                    elif kind == "channels" and mf.BARE_NAME.match(target):
                        # Built-in directory manifests name the registered
                        # channel; resolve the conventional local class target.
                        contributions.append(
                            Contribution(
                                kind=kind,
                                target=_bare_channel_target(child.name),
                                name=target,
                            )
                        )
                    # mf.problems reports invalid target syntax.
            contributions += _declared(data)
        if not _NAME.match(child.name):
            problems.append(f"name: {child.name!r} is not a usable plugin name")
        found.append(
            Found(
                name=child.name,
                source="local",
                root=child,
                manifest=data,
                contributions=tuple(contributions),
                problems=tuple(problems),
                version=str(data.get("version") or ""),
                extra_brings=_other_parts(data),
            )
        )
    return found


def discover(select: EntryPointSource, plugins_dir: Path) -> list[Found]:
    """Both sources; the first of a name wins and an installed package wins
    over a directory, as in noeta. A shadowed plugin is logged, not listed."""
    out: dict[str, Found] = {}
    for item in [*from_entry_points(select), *from_directory(plugins_dir)]:
        kept = out.get(item.name)
        if kept is not None:
            log.warning(
                "plugin %s from %s is shadowed by %s",
                item.name,
                item.root or item.distribution,
                kept.root or kept.distribution,
            )
            continue
        out[item.name] = item
    return list(out.values())
