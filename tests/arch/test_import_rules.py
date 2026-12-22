import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

import pytest

REPO = Path(__file__).resolve().parents[2]

# noeta's public API at the pinned version (its docs/reference/python-api.md, "What is stable"):
# `noeta` itself plus these modules; the rest of noeta is internal. Re-derive when the pin moves.
NOETA_PUBLIC_MODULES = frozenset(
    {
        "noeta",
        "noeta.core.events",
        "noeta.core.types",
        "noeta.core.models",
        "noeta.core.registry",
        "noeta.host.pending",
        "noeta.host.questions",
        "noeta.host.http",
        "noeta.testing",
        "noeta.testing.store_contract",
        "noeta.backends.stores.sqlite",
        "noeta.backends.execenvs.local",
        "noeta.backends.execenvs.container",
    }
)

# Source tree -> top-level packages it must never import.
FORBIDDEN_IMPORTS = {
    "sdk/prakta_sdk": frozenset({"prakta"}),
    "machine/prakta_machine": frozenset({"prakta", "noeta", "psycopg", "psycopg_pool"}),
}

SERVER_PACKAGE = "server/prakta"
# Tests reach a block through its entry point too.
BLOCK_RULE_SOURCES = (SERVER_PACKAGE, "tests")


@dataclass(frozen=True)
class Import:
    path: Path
    line: int
    module: str
    names: tuple[str, ...]  # the names of a `from` import; empty for `import`

    def __str__(self) -> str:
        names = f" ({', '.join(self.names)})" if self.names else ""
        return f"{self.path}:{self.line}: {self.module}{names}"


def write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text))


def python_files(directory: Path) -> list[Path]:
    return sorted(
        path
        for path in directory.rglob("*.py")
        if not any(
            part.startswith(".") or part in {"__pycache__", "node_modules"}
            for part in path.relative_to(directory).parts[:-1]
        )
    )


def module_name(path: Path, source_root: Path) -> str:
    parts = path.relative_to(source_root).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path: Path, module: str | None = None) -> Iterator[Import]:
    """Every import in `path`; relative ones resolved against `module`, or skipped without it."""
    for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(path, node.lineno, alias.name, ())
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            if node.level == 0:
                yield Import(path, node.lineno, node.module or "", names)
            elif module is not None:
                package = module.split(".")
                if path.name != "__init__.py":
                    package = package[:-1]
                base = package[: len(package) - node.level + 1]
                resolved = ".".join([*base, node.module] if node.module else base)
                yield Import(path, node.lineno, resolved, names)


def top_level(module: str) -> str:
    return module.split(".")[0]


# Rules 1 and 4: a source tree never imports the packages listed for it.


def forbidden_import_violations(root: Path, source: str, forbidden: frozenset[str]) -> list[str]:
    return [
        str(found)
        for path in python_files(root / source)
        for found in imports(path)
        if top_level(found.module) in forbidden
    ]


@pytest.mark.parametrize("source", sorted(FORBIDDEN_IMPORTS))
def test_forbidden_imports(source: str) -> None:
    assert python_files(REPO / source), f"{source} has no Python files"
    assert forbidden_import_violations(REPO, source, FORBIDDEN_IMPORTS[source]) == []


@pytest.mark.parametrize("source", sorted(FORBIDDEN_IMPORTS))
def test_forbidden_imports_caught(tmp_path: Path, source: str) -> None:
    forbidden = FORBIDDEN_IMPORTS[source]
    for name in forbidden:
        write(tmp_path / source / f"uses_{name}.py", f"import {name}\nfrom {name}.sub import x\n")
    write(tmp_path / source / "clean.py", "import json\nimport prakta_sdk\nfrom . import clean\n")

    violations = forbidden_import_violations(tmp_path, source, forbidden)

    assert len(violations) == 2 * len(forbidden)
    assert not any("clean.py" in found for found in violations)


# Rule 2: a plugin imports only prakta_sdk, noeta's public modules, stdlib, third-party packages
# and itself.


def plugin_dirs(root: Path) -> list[Path]:
    return sorted(
        path
        for path in (root / "plugins").iterdir()
        if path.is_dir() and not path.name.startswith((".", "_"))
    )


def plugin_packages(plugin: Path) -> set[str]:
    return {
        path.name
        for path in plugin.iterdir()
        if path.name != "tests" and (path / "__init__.py").is_file()
    }


def noeta_public(found: Import) -> bool:
    if found.module in NOETA_PUBLIC_MODULES:
        return True
    return bool(found.names) and all(
        f"{found.module}.{name}" in NOETA_PUBLIC_MODULES for name in found.names
    )


def plugin_violations(root: Path, plugin: Path) -> list[str]:
    own = plugin_packages(plugin)
    others = {
        name for other in plugin_dirs(root) if other != plugin for name in plugin_packages(other)
    }
    violations = []
    for path in python_files(plugin):
        for found in imports(path):
            top = top_level(found.module)
            if top in own:
                continue
            first_party = top == "prakta" or top.startswith("prakta_")
            if (first_party and top != "prakta_sdk") or top in others:
                violations.append(str(found))
            elif top == "noeta" and not noeta_public(found):
                violations.append(f"{found}: not a public noeta module")
    return violations


@pytest.mark.parametrize("plugin", plugin_dirs(REPO), ids=lambda path: path.name)
def test_plugin_imports(plugin: Path) -> None:
    assert python_files(plugin), f"{plugin.name} has no Python files"
    assert plugin_violations(REPO, plugin) == []


def test_plugin_imports_caught(tmp_path: Path) -> None:
    alpha = tmp_path / "plugins" / "alpha"
    write(alpha / "prakta_plugin_alpha" / "__init__.py")
    write(tmp_path / "plugins" / "beta" / "beta_pkg" / "__init__.py")
    write(
        alpha / "prakta_plugin_alpha" / "bad.py",
        """\
        import prakta
        from prakta_machine import cli
        import beta_pkg
        import prakta_plugin_gamma
        from noeta.core.store import Store
        from noeta.core import events, store
        import noeta.host
        """,
    )
    write(
        alpha / "tests" / "test_ok.py",
        """\
        import json
        import httpx
        import prakta_sdk
        from noeta import Extension
        from noeta.core import events
        import noeta.core.types
        from noeta.testing import ScriptedProvider
        from prakta_plugin_alpha import bad
        from . import helpers
        """,
    )

    violations = plugin_violations(tmp_path, alpha)

    assert len(violations) == 7
    assert all("bad.py" in found for found in violations)


# Rule 3: the server never names a built-in plugin.


def words(text: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", text)]


def mentions(text: str, name: str) -> bool:
    needle, haystack = words(name), words(text)
    return any(
        haystack[i : i + len(needle)] == needle for i in range(len(haystack) - len(needle) + 1)
    )


def plugin_name_violations(root: Path, name: str) -> list[str]:
    violations = []
    for path in python_files(root / SERVER_PACKAGE):
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            texts = [
                value
                for field in ("id", "attr", "name", "arg", "asname", "module")
                if isinstance(value := getattr(node, field, None), str)
            ]
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.append(node.value)
            violations += [
                f"{path}:{getattr(node, 'lineno', 0)}: {text!r}"
                for text in texts
                if mentions(text, name)
            ]
    return violations


@pytest.mark.parametrize("name", [path.name for path in plugin_dirs(REPO)])
def test_server_never_names_plugin(name: str) -> None:
    assert python_files(REPO / SERVER_PACKAGE)
    assert plugin_name_violations(REPO, name) == []


def test_server_names_plugin_caught(tmp_path: Path) -> None:
    write(tmp_path / "plugins" / "example_card" / "pyproject.toml")
    write(tmp_path / "plugins" / "web" / "pyproject.toml")
    write(
        tmp_path / SERVER_PACKAGE / "bad.py",
        """\
        import prakta_plugin_example_card
        def load_example_card(): ...
        CARD = "example-card"
        class ExampleCard: ...
        page = f"/cards/{x}/example_card"
        """,
    )
    write(
        tmp_path / SERVER_PACKAGE / "clean.py",
        """\
        websocket = "webhooks"
        example = "card example"
        """,
    )

    violations = [
        found
        for path in plugin_dirs(tmp_path)
        for found in plugin_name_violations(tmp_path, path.name)
    ]

    assert len(violations) == 5
    assert all("bad.py" in found for found in violations)


# Rule 5: outside block X, code imports only `prakta.X`, never `prakta.X.<module>`.


def blocks(root: Path) -> set[str]:
    package = root / SERVER_PACKAGE
    return {path.name for path in package.iterdir() if (path / "__init__.py").is_file()}


def block_violations(root: Path) -> list[str]:
    package = root / SERVER_PACKAGE
    known = blocks(root)
    violations = []
    for source in BLOCK_RULE_SOURCES:
        for path in python_files(root / source):
            module = module_name(path, package.parent) if path.is_relative_to(package) else None
            own = module.split(".")[1] if module and "." in module else None
            for found in imports(path, module):
                parts = found.module.split(".")
                if parts[0] != "prakta" or len(parts) < 2 or parts[1] not in known:
                    continue
                block = parts[1]
                if block == own:
                    continue
                submodules = [
                    name
                    for name in found.names
                    if (package / block / f"{name}.py").is_file()
                    or (package / block / name / "__init__.py").is_file()
                ]
                if len(parts) > 2 or submodules:
                    violations.append(f"{found}: import from prakta.{block} instead")
    return violations


def test_block_entry_points() -> None:
    assert (REPO / SERVER_PACKAGE / "__init__.py").is_file()
    assert block_violations(REPO) == []


def test_block_entry_points_caught(tmp_path: Path) -> None:
    package = tmp_path / SERVER_PACKAGE
    write(package / "__init__.py")
    write(
        package / "app.py",
        """\
        import prakta.workers.queue
        from prakta.workers.queue import Queue
        from prakta.workers import queue
        from .workers.queue import Queue
        from prakta.workers import Queue
        from prakta import workers
        import prakta.workers
        from prakta.cli import main
        """,
    )
    write(package / "cli.py")
    write(package / "workers" / "__init__.py", "from .queue import Queue\n")
    write(
        package / "workers" / "queue.py",
        """\
        from prakta.workers.store import Store
        from ..chat.room import Room
        """,
    )
    write(package / "workers" / "store.py")
    write(package / "chat" / "__init__.py")
    write(package / "chat" / "room.py")
    write(
        tmp_path / "tests" / "server" / "workers" / "test_queue.py",
        """\
        from prakta.workers.queue import Queue
        from prakta.workers import Queue
        """,
    )

    violations = block_violations(tmp_path)

    assert sorted(found.split(": ")[0].split("/")[-1] for found in violations) == [
        "app.py:1",
        "app.py:2",
        "app.py:3",
        "app.py:4",
        "queue.py:2",
        "test_queue.py:1",
    ]
