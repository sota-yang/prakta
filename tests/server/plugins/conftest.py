from __future__ import annotations

import json
import sys
import textwrap
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest

import prakta_sdk
from prakta.auth import Auth
from prakta.db import Database
from prakta.plugins import Plugins

VIEW_MODULE = """\
import prakta_sdk

CALLS = []


async def hello(ctx, target):
    CALLS.append(target)
    greeting = ctx.settings.get("greeting", "")
    return prakta_sdk.Rows(rows=(prakta_sdk.Row(text=greeting, aside=str(len(CALLS))),))
"""


def _view(name: str, run: str, *places: str, **more: Any) -> dict[str, Any]:
    """One entry of a manifest's ``views``."""
    return {"name": name, "title": name.title(), "places": [*places], "run": run, **more}


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    """A freshly migrated schema ``prakta`` per test."""
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    database = Database(database_url, min_size=1, max_size=4)
    await database.open()
    await database.migrate()
    yield database
    await database.close()


@pytest.fixture
async def auth(db: Database, tmp_path: Path) -> Auth:
    auth = Auth(db, secrets_path=tmp_path / "home" / "secrets.json")
    await auth.initialize()
    return auth


@dataclass
class FakeNoetaHost:
    """What the plugins block calls on the noeta host."""

    extensions: list[Any] = field(default_factory=list)
    channels: list[Any] = field(default_factory=list)

    def register_extension(self, factory: Any, *, plugin: str = "") -> None:
        self.extensions.append(factory)

    def register_channel(self, channel: Any) -> None:
        self.channels.append(channel)

    async def unregister_channel(self, channel: Any) -> None:
        self.channels.remove(channel)

    def channel_health(self) -> list[dict[str, Any]]:
        return []


@pytest.fixture
def host() -> FakeNoetaHost:
    return FakeNoetaHost()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    path = tmp_path / "data"
    (path / "plugins").mkdir(parents=True)
    return path


def no_entry_points(_group: str) -> list[Any]:
    return []


async def start(plugins: Plugins) -> None:
    """Start with every plugin directory switched on, as after the owner did
    it; one whose manifest says off by default stays off."""
    await plugins.grants.load()
    for item in await plugins.sync_installs():
        manifest = (await plugins.get(item["id"]))["manifest"]
        if item["source"] == "local" and manifest.get("enabled_by_default", True):
            await plugins.enable(item["id"])
    await plugins.start()


@pytest.fixture
def make_plugins(db: Database, auth: Auth, host: FakeNoetaHost, data_dir: Path):
    """Build a ``Plugins`` the way the container does; directory plugins
    only unless ``entry_points`` is given."""

    def make(**kwargs: Any) -> Plugins:
        kwargs.setdefault("entry_points", no_entry_points)
        return Plugins(db, auth, cast(Any, host), data_dir=data_dir, **kwargs)

    return make


def _write_plugin(
    root: Path,
    name: str,
    *,
    manifest: dict[str, Any] | None = None,
    modules: dict[str, str] | None = None,
    brings: dict[str, list[str]] | None = None,
) -> Path:
    """A plugin directory ``root/<name>`` with a manifest and modules."""
    plugin = root / name
    (plugin / ".noeta-plugin").mkdir(parents=True, exist_ok=True)
    data = {
        "name": name,
        "version": "0.1.0",
        "description": f"{name} for tests",
        "api": prakta_sdk.API,
    }
    if brings is not None:
        data["brings"] = brings
    elif modules is None or f"{name}_view" in modules:
        data["views"] = [_view(name, f"{name}_view:hello", "home", icon="doc")]
    data.update(manifest or {})
    (plugin / ".noeta-plugin" / "plugin.json").write_text(json.dumps(data))
    for module, text in (modules if modules is not None else {f"{name}_view": VIEW_MODULE}).items():
        path = plugin / f"{module.replace('.', '/')}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return plugin


@pytest.fixture(autouse=True)
def restore_import_state(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Test plugins go on sys.path and into sys.modules; undo that. A built-in
    one loaded from its folder takes its modules along when unloaded, which its
    own tests in this process hold on to."""
    path, modules = list(sys.path), dict(sys.modules)
    yield
    sys.path[:] = path
    sys.modules.update(modules)
    base = tmp_path_factory.getbasetemp().resolve()
    for name, module in list(sys.modules.items()):
        origin = getattr(module, "__file__", None)
        if origin and Path(origin).resolve().is_relative_to(base):
            del sys.modules[name]


@pytest.fixture
def view() -> Any:
    """``view(name, "module:function", *places)``: an entry of ``views``."""
    return _view


@pytest.fixture
def view_module() -> str:
    """The test view module plugin directories carry by default."""
    return VIEW_MODULE


@pytest.fixture
def write_plugin() -> Any:
    """``write_plugin(root, name, manifest=, modules=, brings=)``."""
    return _write_plugin


def _fake_distribution(site: Path) -> None:
    """An installed distribution on ``site`` bringing one of every Prakta kind
    through entry points, with its manifest beside its package code."""
    package = site / "prakta_fake_kinds"
    (package / ".noeta-plugin").mkdir(parents=True)
    (package / ".noeta-plugin" / "plugin.json").write_text(
        json.dumps(
            {
                "name": "fake_kinds",
                "version": "1.2.3",
                "api": prakta_sdk.API,
                "title": "Fake",
                "views": [_view("count", "prakta_fake_kinds:count", "home", "side")],
            }
        )
    )
    (package / "__init__.py").write_text(
        textwrap.dedent(
            """\
            import prakta_sdk


            async def count(ctx, target):
                return prakta_sdk.Number(value=3, label=target.bot_id or "fakes")


            class FakeJob(prakta_sdk.Job):
                default_schedule = "*/5 * * * *"

                async def run(self, ctx):
                    return None


            class FakeWorker(prakta_sdk.Worker):
                name = "fake_worker"

                def models(self):
                    return ()

                async def check(self, machine):
                    raise NotImplementedError

                async def found(self, machine):
                    return ()

                async def start(self, *args, **kwargs):
                    raise NotImplementedError

                async def attach(self, machine, run_id, after_line=0):
                    raise NotImplementedError
            """
        )
    )
    info = site / "prakta_fake_kinds-1.2.3.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: prakta-fake-kinds\nVersion: 1.2.3\n"
    )
    (info / "entry_points.txt").write_text(
        textwrap.dedent(
            """\
            [prakta.jobs]
            fake_job = prakta_fake_kinds:FakeJob

            [prakta.workers]
            fake_worker = prakta_fake_kinds:FakeWorker
            """
        )
    )


@pytest.fixture
def installed_distribution(tmp_path: Path) -> Path:
    """The ``prakta-fake-kinds`` distribution importable from ``sys.path``
    (removed again by ``restore_import_state``)."""
    site = tmp_path / "site"
    _fake_distribution(site)
    sys.path.append(str(site))
    return site
