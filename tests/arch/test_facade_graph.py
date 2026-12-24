"""Architecture rule: the block facade dependency graph is acyclic and the
composition root in ``prakta.app`` constructs every facade in a valid order.

Each block's public ``__init__.py`` re-exports exactly one ``Facade``
subclass (plus value types). Hard constructor dependencies are declared as
``dependencies``; runtime seams (extensions/hosts registered after
construction) are not edges and are installed by ``build_container``.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from prakta import Facade

REPO = Path(__file__).resolve().parents[2]
SERVER_PACKAGE = REPO / "server" / "prakta"
APP_PY = SERVER_PACKAGE / "app.py"

# Blocks that expose a facade. ``db`` is the foundation; ``api`` is the top.
EXPECTED_BLOCKS = frozenset(
    {
        "db",
        "auth",
        "models",
        "live",
        "agents",
        "machines",
        "projects",
        "sessions",
        "things",
        "asks",
        "routing",
        "schedules",
        "usage",
        "plugins",
        "noeta_host",
        "workers",
        "commands",
        "api",
    }
)


def block_dirs() -> list[Path]:
    return sorted(
        p
        for p in SERVER_PACKAGE.iterdir()
        if p.is_dir() and (p / "__init__.py").is_file() and p.name != "__pycache__"
    )


def facades_by_block() -> dict[str, type[Facade]]:
    out: dict[str, type[Facade]] = {}
    for path in block_dirs():
        module = importlib.import_module(f"prakta.{path.name}")
        classes = [
            getattr(module, name)
            for name in dir(module)
            if isinstance(getattr(module, name), type)
            and issubclass(getattr(module, name), Facade)
            and getattr(module, name) is not Facade
            and getattr(module, name).__module__.startswith(f"prakta.{path.name}")
        ]
        assert len(classes) == 1, (
            f"prakta.{path.name} must re-export exactly one Facade subclass, "
            f"found {[c.__name__ for c in classes]}"
        )
        out[path.name] = classes[0]
    return out


def test_all_expected_blocks_present() -> None:
    assert {p.name for p in block_dirs()} >= EXPECTED_BLOCKS


def test_facade_graph_is_acyclic() -> None:
    facades = facades_by_block()
    names = {cls.__name__: block for block, cls in facades.items()}

    # Every declared dependency is a known facade.
    for block, cls in facades.items():
        for dep in cls.dependencies:
            assert issubclass(dep, Facade), f"{block}: dependency {dep!r} is not a Facade"
            assert dep.__name__ in names, (
                f"{block}: dependency {dep.__name__} is not a block facade"
            )

    # Kahn's algorithm over class-name edges.
    indegree: dict[str, int] = {name: 0 for name in names}
    edges: dict[str, list[str]] = {name: [] for name in names}
    for _block, cls in facades.items():
        for dep in cls.dependencies:
            dependent = cls.__name__
            dependency = dep.__name__
            edges[dependency].append(dependent)
            indegree[dependent] += 1

    queue = sorted(name for name, deg in indegree.items() if deg == 0)
    seen: list[str] = []
    while queue:
        node = queue.pop(0)
        seen.append(node)
        for dependent in sorted(edges[node]):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                queue.append(dependent)
                queue.sort()
    assert len(seen) == len(names), f"facade dependency cycle detected: {names}"


def _construction_order() -> list[str]:
    """Class names constructed directly inside ``build_container``."""
    tree = ast.parse(APP_PY.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "build_container":
            order: list[str] = []
            for sub in ast.walk(node):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id[0].isupper()
                ):
                    order.append(sub.func.id)
            return order
    raise AssertionError("build_container not found in app.py")


def test_app_composition_matches_graph() -> None:
    facades = facades_by_block()
    names = {cls.__name__: block for block, cls in facades.items()}
    order = _construction_order()

    # Every facade is constructed in the composition root.
    for cls_name in names:
        assert cls_name in order, f"app.py does not construct {cls_name}"

    # Construction respects every declared dependency edge.
    first = {name: order.index(name) for name in order if name in names}
    for _block, cls in facades.items():
        for dep in cls.dependencies:
            assert first[dep.__name__] < first[cls.__name__], (
                f"app.py constructs {cls.__name__} before its dependency {dep.__name__}"
            )


def _snake(name: str) -> str:
    out = []
    for i, ch in enumerate(name):
        if ch.isupper() and i > 0:
            out.append("_")
        out.append(ch.lower())
    return "".join(out)


def test_api_declares_every_block_it_receives() -> None:
    facades = facades_by_block()
    api = facades["api"]
    expected_kwargs = {_snake(dep.__name__) for dep in api.dependencies}
    tree = ast.parse(APP_PY.read_text())
    kwargs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Api":
            kwargs = {kw.arg for kw in node.keywords if kw.arg}
    assert expected_kwargs <= kwargs


@pytest.mark.parametrize("block", sorted(EXPECTED_BLOCKS))
def test_block_init_exports_facade(block: str) -> None:
    module = importlib.import_module(f"prakta.{block}")
    assert any(
        isinstance(obj, type) and issubclass(obj, Facade) and obj is not Facade
        for obj in vars(module).values()
    ), f"prakta.{block} has no Facade export"
