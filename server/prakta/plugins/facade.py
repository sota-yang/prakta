# ruff: noqa: RUF001
"""The ``plugins`` block: discovery, manifests, settings/secrets, kinds, market.

Implements Decisions 25-29. Plugins come from entry points of installed
packages (groups ``prakta.workers|jobs|plugins`` plus noeta's own
``noeta.channels`` and ``noeta.plugins``) and from plugin directories under
``<data dir>/plugins/<name>/`` whose manifest ``brings`` lists ``module:attr``
per kind. Actions, events, views, model sources and openers are declared in
the manifest either way. Third-party code is not isolated: it runs in the server process with
the owner's file, secret and network reach. MCP declarations default to
``audience: owner`` and are filtered by conversation before noeta resolves
their credentials. Installed metadata and typed settings live in Postgres;
secrets live in the owner secrets file. Market entries are pinned to commits
in a git marketplace repo; install copies code and runs nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import shutil
import tempfile
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any, Literal, cast

from psycopg import AsyncConnection, DataError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import prakta_sdk
from prakta import Facade, config
from prakta.auth import Auth
from prakta.db import Database
from prakta.noeta_host import NoetaHost

from . import manifest as mf
from . import market
from .accounts import SignIns
from .discovery import EntryPointSource, Found, discover, from_directory
from .grants import Grants, Mode
from .loading import (
    Loaded,
    LoadError,
    Made,
    as_noeta_channel,
    check_account,
    load,
    run_check,
    unload,
)
from .market import MarketError
from .parts import (
    ActionFailed,
    PluginAction,
    PluginChannel,
    PluginEvent,
    PluginJob,
    PluginModels,
    PluginWorker,
    ViewFailed,
    checked_source,
    result_shape,
    said,
    shape_json,
)
from .settings import check_input, missing, resolve, split

log = logging.getLogger("prakta.plugins")

#: How long one view may take to produce its data.
DATA_TIMEOUT = 30.0
#: Signing in somewhere to see whether a plugin works.
CHECK_TIMEOUT = 60.0
#: Seconds until one that is looked at unasked counts as not there; somebody waits for the rest.
LOOK_TIMEOUT = 10.0
#: Turning a file into something to look at can mean converting it first.
OPEN_TIMEOUT = 180.0

#: How long an action may work before its caller is told it failed.
ACTION_TIMEOUT = 300.0
#: How long a reported event's key is remembered.
EVENT_MEMORY_DAYS = 180


class PluginConflict(Exception):
    """The request clashes with the plugin's state (HTTP 409)."""


async def _rows(conn: AsyncConnection[Any], sql: str, params: Any = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql), params)
    return await cursor.fetchall()


def _installed_entry_points(group: str) -> Iterable[EntryPoint]:
    return entry_points(group=group)


async def _nothing() -> None: ...


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _integer(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _checked(
    ok: bool, text: str, *, account: str = "", missing: Sequence[str] = ()
) -> dict[str, Any]:
    return {
        "ok": ok,
        "text": text or ("可用" if ok else "不可用"),
        "account": account or None,
        "missing": list(missing),
    }


class Plugins(Facade):
    """Discovery, lifecycle and contribution lookup for plugins.

    Invariants:

    * A plugin imports only ``prakta_sdk`` and public noeta (enforced by
      ``tests/arch``); the server never imports a plugin package by name
      except through entry points or a plugin directory's manifest.
    * A plugin whose manifest fails ``schemas/plugin.schema.json`` or targets
      another ``api``/``ui_api`` is listed but not loaded; its problems name
      exactly what differs.
    * Settings are stored per plugin in ``plugin_settings``; secrets go to
      :class:`prakta.auth.Auth` and are never returned, stored with settings
      or logged.
    * Disabling a plugin removes everything it brings and declares from the
      active registries but keeps its settings. Channels start and stop with
      enable/disable through the noeta host; noeta extensions are handed to
      the host at :meth:`start` and still need a restart to add or remove
      (``restart_required``).
    * Installed packages (``bundled``) can be disabled, not uninstalled.
    """

    dependencies = (Database, Auth, NoetaHost)

    def __init__(
        self,
        db: Database,
        auth: Auth,
        noeta_host: NoetaHost,
        *,
        data_dir: Path | None = None,
        entry_points: EntryPointSource | None = None,
    ) -> None:
        self.db = db
        self.auth = auth
        self.noeta_host = noeta_host
        self.data_dir = data_dir or config.data_dir()
        self._select = entry_points or _installed_entry_points
        self._found: dict[str, Found] = {}
        self._rows: dict[str, dict[str, Any]] = {}
        self._loaded: dict[str, Loaded] = {}
        self._load_errors: dict[str, str] = {}
        #: Failed new-version update -> (actual problem, possible import side
        #: effects). The previous version stays loaded underneath this error.
        self._update_errors: dict[str, tuple[str, bool]] = {}
        self._settings: dict[str, dict[str, Any]] = {}
        self._notes: dict[str, str] = {}
        self._listeners: list[Callable[[], Awaitable[None]]] = []
        #: Plugins whose noeta extension factories the host built at start;
        #: adding or removing extensions still needs a process restart.
        self._host_extensions: set[str] = set()
        #: Plugin name -> its live channel objects -> the noeta wrappers
        #: registered with the host (channels start and stop at runtime).
        self._host_channels: dict[str, dict[Any, Any]] = {}
        self._lock = asyncio.Lock()
        #: Plugins that are off, loaded while something of theirs is asked, and
        #: how many ask.
        self._borrowed: dict[str, Loaded] = {}
        self._borrowers: Counter[str] = Counter()
        self._sign_ins = SignIns(self._sign_in_changed)
        self._sign_in_listeners: list[Callable[[], Awaitable[None]]] = []
        self._telling: set[asyncio.Task[None]] = set()
        #: Channel objects that have something to listen to.
        self._wanted: set[Any] = set()
        self._machine: Callable[[], prakta_sdk.Machine | None] = lambda: None
        self._channels_changed: Callable[[], Awaitable[None]] = _nothing
        self._bots: Callable[[], Awaitable[Sequence[prakta_sdk.BotInfo]]] | None = None
        self._models: Callable[[], Awaitable[Sequence[prakta_sdk.ConnectedModel]]] | None = None
        self.grants = Grants(db)
        self._event_listeners: list[Callable[[PluginEvent], Awaitable[None]]] = []

    @property
    def plugins_dir(self) -> Path:
        """Where plugin directories (market installs) live."""
        return self.data_dir / "plugins"

    def plugin_data_dir(self, name: str) -> Path:
        return self.data_dir / "plugin-data" / name

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        """Discover, load the enabled plugins and hand their noeta extensions
        and channels to the noeta host (before the host starts)."""
        await self.grants.load()
        await self.sync_installs()
        async with self.db.transaction() as conn:
            # An action the last process was running has no one left to finish it.
            await conn.execute(
                "UPDATE prakta.action_runs SET status = 'failed', finished_at = now(), "
                "text = '服务重启，执行中断' WHERE status = 'running'"
            )
            await conn.execute(
                "DELETE FROM prakta.plugin_events WHERE at < now() - make_interval(days => %s)",
                (EVENT_MEMORY_DAYS,),
            )
        for name, loaded in sorted(self._loaded.items()):
            for factory in loaded.get("extensions").values():
                self.noeta_host.register_extension(factory, plugin=name)
            if loaded.get("extensions"):
                self._host_extensions.add(name)
        await self._sync_host_channels()

    async def _sync_host_channels(self) -> None:
        """Run exactly the active plugins' channels under the noeta host: a
        channel whose plugin was disabled (or reloaded, making a new one)
        stops, a new one starts."""
        active: dict[str, set[Any]] = {}
        wanted = set()
        for plugin, _item, channel in self._active("channels").values():
            if await self._is_wanted(plugin, channel):
                wanted.add(channel)
                active.setdefault(plugin, set()).add(channel)
        self._wanted = wanted
        await self._channels_changed()
        for plugin, running in list(self._host_channels.items()):
            for channel in [c for c in running if c not in active.get(plugin, set())]:
                await self.noeta_host.unregister_channel(running.pop(channel))
            if not running:
                del self._host_channels[plugin]
        for plugin, channels in active.items():
            running = self._host_channels.setdefault(plugin, {})
            for channel in channels - set(running):
                running[channel] = as_noeta_channel(channel)
                self.noeta_host.register_channel(running[channel])

    async def _is_wanted(self, plugin: str, channel: Any) -> bool:
        if not isinstance(channel, prakta_sdk.Channel):
            return True
        try:
            return await asyncio.wait_for(channel.wanted(self.context(plugin)), CHECK_TIMEOUT)
        except Exception:
            log.exception("plugin %s: channel %s could not be asked", plugin, channel.name)
            return False

    def set_bot_list(self, bots: Callable[[], Awaitable[Sequence[prakta_sdk.BotInfo]]]) -> None:
        """What :meth:`prakta_sdk.PluginContext.bots` answers."""
        self._bots = bots

    def set_model_list(
        self, models: Callable[[], Awaitable[Sequence[prakta_sdk.ConnectedModel]]]
    ) -> None:
        """What :meth:`prakta_sdk.PluginContext.models` answers."""
        self._models = models

    def set_machine_provider(self, provider: Callable[[], prakta_sdk.Machine | None]) -> None:
        """Where :meth:`context` finds the main machine when its caller
        names none (the composition root hands in the machines block's)."""
        self._machine = provider

    def set_channel_listener(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Call ``callback`` when :meth:`channels` may answer something else,
        before a new one starts."""
        self._channels_changed = callback

    def on_change(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Call ``callback`` after the active plugin set changes (enable,
        disable, settings, install, update, uninstall)."""
        self._listeners.append(callback)

    async def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                await callback()
            except Exception:
                log.exception("a plugin change listener failed")

    def on_sign_in(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Call ``callback`` when a sign-in begins, has an address or ends."""
        self._sign_in_listeners.append(callback)

    def _sign_in_changed(self) -> None:
        for callback in self._sign_in_listeners:
            task = asyncio.ensure_future(callback())
            self._telling.add(task)
            task.add_done_callback(self._telling.discard)

    # ------------------------------------------------------------ discovery

    async def discover(self) -> list[dict[str, Any]]:
        """Scan entry points and plugin directories without loading anything.

        Returns ``{name, source, path, brings, problems}`` per plugin.
        """
        found = await asyncio.to_thread(discover, self._select, self.plugins_dir)
        return [
            {
                "name": f.name,
                "source": f.source,
                "path": str(f.root or ""),
                "brings": f.brings(),
                "problems": list(f.problems),
            }
            for f in found
        ]

    async def sync_installs(self) -> list[dict[str, Any]]:
        """Upsert discovered plugins into ``plugin_installs``, load the
        enabled ones that are sound and return every descriptor."""
        async with self._lock:
            found = await asyncio.to_thread(discover, self._select, self.plugins_dir)
            async with self.db.transaction() as conn:
                for item in found:
                    await self._upsert(conn, item)
                await self._forget_gone(conn, [f.name for f in found])
                await self._refresh(conn)
            self._found = {f.name: f for f in found}
            for name in {*self._found, *self._loaded}:
                self._apply(name)
        return await self.list_installed()

    async def _forget_gone(self, conn: AsyncConnection[Any], there: list[str]) -> None:
        """Drop the records of packages Prakta came with once and no longer
        does, unless the owner turned one on or set it up."""
        gone = await _rows(
            conn,
            "SELECT name, manifest FROM prakta.plugin_installs i"
            " WHERE bundled AND NOT enabled AND name <> ALL(%s) AND NOT EXISTS"
            " (SELECT FROM prakta.plugin_settings s WHERE s.plugin_name = i.name)",
            (there,),
        )
        for row in gone:
            # One that is on from the start was turned off by the owner.
            if mf.included(row["manifest"]) or await self.auth.plugin_secrets(row["name"]).keys():
                continue
            await conn.execute("DELETE FROM prakta.plugin_installs WHERE name = %s", (row["name"],))
            log.info("plugin %s no longer comes with Prakta", row["name"])

    async def _upsert(self, conn: AsyncConnection[Any], found: Found, **source: str) -> None:
        manifest = found.manifest
        origin = source.get("source") or ("entrypoint" if found.source == "entrypoint" else "local")
        await conn.execute(
            """
            INSERT INTO prakta.plugin_installs
                (name, version, description, api, ui_api, brings, manifest, source,
                 source_url, source_commit, source_subdir, market_id, install_path,
                 bundled, error, enabled)
            VALUES (%(name)s, %(version)s, %(description)s, %(api)s, %(ui_api)s, %(brings)s,
                    %(manifest)s, %(source)s, %(url)s, %(commit)s, %(subdir)s, %(market)s,
                    %(path)s, %(bundled)s, %(error)s, %(enabled)s)
            ON CONFLICT (name) DO UPDATE SET
                version = EXCLUDED.version,
                description = EXCLUDED.description,
                api = EXCLUDED.api,
                ui_api = EXCLUDED.ui_api,
                brings = EXCLUDED.brings,
                manifest = EXCLUDED.manifest,
                -- a directory installed from a market stays a market install
                source = CASE WHEN EXCLUDED.source = 'local'
                              AND prakta.plugin_installs.source IN ('market', 'git')
                         THEN prakta.plugin_installs.source ELSE EXCLUDED.source END,
                source_url = COALESCE(NULLIF(EXCLUDED.source_url, ''),
                                      prakta.plugin_installs.source_url),
                source_commit = COALESCE(NULLIF(EXCLUDED.source_commit, ''),
                                         prakta.plugin_installs.source_commit),
                source_subdir = CASE WHEN EXCLUDED.source_url = ''
                                THEN prakta.plugin_installs.source_subdir
                                ELSE EXCLUDED.source_subdir END,
                market_id = COALESCE(NULLIF(EXCLUDED.market_id, ''),
                                     prakta.plugin_installs.market_id),
                install_path = EXCLUDED.install_path,
                bundled = EXCLUDED.bundled,
                error = EXCLUDED.error
            """,
            {
                "name": found.name,
                "version": str(manifest.get("version") or found.version or ""),
                "description": str(manifest.get("description") or ""),
                "api": _integer(manifest.get("api")),
                "ui_api": _integer(manifest.get("ui_api")),
                "brings": Jsonb(found.brings()),
                "manifest": Jsonb(manifest),
                "source": origin,
                "url": source.get("url", ""),
                "commit": source.get("commit", ""),
                "subdir": source.get("subdir", ""),
                "market": source.get("market", ""),
                "path": str(found.root or ""),
                "bundled": found.source == "entrypoint",
                "error": "\n".join(found.problems),
                # Only the first install takes the default; later the owner's choice
                # stands. A folder put there by hand or by a Bot waits for the owner.
                "enabled": origin != "local" and mf.included(manifest),
            },
        )

    async def _refresh(self, conn: AsyncConnection[Any]) -> None:
        rows = await _rows(conn, "SELECT * FROM prakta.plugin_installs ORDER BY name")
        stored = await _rows(conn, "SELECT plugin_name, key, value FROM prakta.plugin_settings")
        self._rows = {r["name"]: r for r in rows}
        values: dict[str, dict[str, Any]] = {}
        for row in stored:
            values.setdefault(row["plugin_name"], {})[row["key"]] = row["value"]
        self._settings = {
            name: resolve(self._manifest(name), values.get(name, {})) for name in self._rows
        }

    def _manifest(self, name: str) -> dict[str, Any]:
        found = self._found.get(name)
        if found is not None:
            return found.manifest
        row = self._rows.get(name)
        manifest = row.get("manifest") if row else None
        return manifest if isinstance(manifest, dict) else {}

    def icon_for_worker(self, name: str) -> str | None:
        """The manifest icon of the plugin bringing worker ``name``."""
        return self._contribution_icon("workers", name)

    def title_for_worker(self, name: str) -> str | None:
        """The manifest display title of the plugin bringing worker ``name``."""
        return self._contribution_title("workers", name)

    def icon_for_channel(self, name: str) -> str | None:
        """The manifest icon of the plugin bringing channel ``name``."""
        return self._contribution_icon("channels", name)

    def _contribution_title(self, kind: str, name: str) -> str | None:
        for plugin, item, _obj in self._active(kind).values():
            if item == name:
                title = self._manifest(plugin).get("title")
                return str(title) if title else None
        # The plugin may be disabled after the worker's last session; the
        # stored manifest still carries its display title.
        for plugin, row in self._rows.items():
            if self._brings_names(row, kind, name):
                title = self._manifest(plugin).get("title")
                return str(title) if title else None
        return None

    def _contribution_icon(self, kind: str, name: str) -> str | None:
        # A loaded contribution may carry its own icon; otherwise its manifest.
        for plugin, item, obj in self._active(kind).values():
            if item == name:
                icon = getattr(obj, "icon", "") or self._manifest(plugin).get("icon")
                return str(icon) if icon else None
        # A session can outlive the plugin's disablement: the stored manifest
        # still names the icon for a contribution it used to bring.
        for plugin, row in self._rows.items():
            if self._brings_names(row, kind, name):
                icon = self._manifest(plugin).get("icon")
                return str(icon) if icon else None
        return None

    @staticmethod
    def _brings_names(row: Mapping[str, Any], kind: str, name: str) -> bool:
        brings = row.get("brings")
        if not isinstance(brings, dict):
            return False
        wanted = re.sub(r"[\s_-]", "", name).lower()
        for target in brings.get(kind) or []:
            target = str(target)
            if target == name:
                return True
            # Directory manifests name ``module:Attr`` while the worker's
            # runtime name is the class's ``name`` (e.g. title_worker vs
            # TitleWorker); compare normalized spellings.
            attr = target.rsplit(":", 1)[-1]
            if re.sub(r"[\s_-]", "", attr).lower() == wanted:
                return True
        return False

    def _problems(self, name: str) -> list[str]:
        found = self._found.get(name)
        if found is None:
            return ["not found any more: neither an installed package nor a plugin directory"]
        out = list(found.problems)
        if name in self._load_errors:
            out.append(f"load: {self._load_errors[name]}")
        if name in self._update_errors:
            problem, _restart = self._update_errors[name]
            out.append(f"update: {problem}")
        return out

    def _apply(self, name: str) -> None:
        """Load or unload ``name`` to match its enabled flag and soundness."""
        row = self._rows.get(name)
        found = self._found.get(name)
        wanted = bool(row and row["enabled"]) and found is not None and not found.problems
        if not wanted:
            self._unload(name)
            return
        if name in self._loaded or found is None:
            return
        try:
            made = Made(context=self.context(name), data_dir=self.plugin_data_dir(name))
            self._loaded[name] = load(found, made)
            self._load_errors.pop(name, None)
        except LoadError as exc:
            self._load_errors[name] = str(exc)
            log.warning("plugin %s did not load: %s", name, exc)

    def _unload(self, name: str) -> None:
        loaded = self._loaded.pop(name, None)
        if loaded is not None:
            unload(loaded)
        self._load_errors.pop(name, None)

    def _require(self, name: str) -> dict[str, Any]:
        row = self._rows.get(name)
        if row is None:
            raise KeyError(f"no plugin {name!r}")
        return row

    # ------------------------------------------------------------- registry

    async def list_installed(
        self, *, kind: str | None = None, q: str | None = None, enabled_only: bool = False
    ) -> list[dict[str, Any]]:
        """Installed plugins as the plugins page lists them, grouped by kind
        (``channel, worker, connection, card, capability``) then by name."""
        updates = await self._market_updates()
        out = []
        for name in self._rows:
            item = await self._describe(name, updates)
            if kind and item["kind"] != kind:
                continue
            if enabled_only and not item["enabled"]:
                continue
            if q and q.lower() not in " ".join((name, item["name"], item["desc"])).lower():
                continue
            out.append(item)
        order = {k: i for i, k in enumerate(mf.PLUGIN_KINDS)}
        return sorted(out, key=lambda p: (order.get(p["kind"], len(order)), p["id"]))

    async def get(self, name: str) -> dict[str, Any]:
        """One plugin's page: the list descriptor plus its settings schema,
        resolved settings (never secrets) and where its code lives."""
        self._require(name)
        item = await self._describe(name, await self._market_updates())
        manifest = self._manifest(name)
        configured = set(await self.auth.plugin_secrets(name).keys())
        found = self._found.get(name)
        item.update(
            settings_schema=mf.setting_fields(manifest),
            secrets_schema=[
                {**f, "configured": f.get("key") in configured} for f in mf.secret_fields(manifest)
            ],
            settings=dict(self._settings.get(name, {})),
            secrets_configured=sorted(configured),
            distribution=found.distribution if found else "",
            manifest=manifest,
        )
        return item

    async def _describe(self, name: str, updates: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
        row = self._rows[name]
        manifest = self._manifest(name)
        found = self._found.get(name)
        loaded = self._loaded.get(name)
        if loaded is not None:
            brings = {kind: sorted(items) for kind, items in loaded.items.items() if items}
            if found is not None:
                for kind, names in found.extra_brings.items():
                    brings.setdefault(kind, names)
        else:
            brings = found.brings() if found else dict(row.get("brings") or {})
        problems = self._problems(name)
        secrets_set = set(await self.auth.plugin_secrets(name).keys())
        lacking = missing(manifest, self._settings.get(name, {}), secrets_set)
        host_kinds = bool(brings.get("extensions"))
        update_restart = self._update_errors.get(name, ("", False))[1]
        channel_names = set(brings.get("channels") or [])
        health = self.noeta_host.channel_health() if channel_names else []
        stopped = next((h for h in health if h["name"] in channel_names and not h["running"]), None)
        sub = ""
        if stopped is not None and stopped.get("last_error"):
            sub = f"渠道已停止，稍后自动重启：{stopped['last_error']}"
        elif problems:
            load_state = "previous version still loaded" if loaded is not None else "not loaded"
            sub = f"{load_state}: {'; '.join(problems)}"
        declared = dict(manifest.get("brings") or {})
        for kind in mf.KINDS:
            if kind in brings:
                declared[kind] = brings[kind]
        gives = market.capability_gives(manifest, declared)
        sections = (
            [
                {
                    "title": "清单声明",
                    "rows": [{"label": g["what"], "value": g["detail"]} for g in gives],
                }
            ]
            if gives
            else []
        )
        return {
            "id": name,
            "kind": mf.plugin_kind(manifest, brings),
            "icon": str(manifest.get("icon") or ""),
            "name": str(manifest.get("title") or name),
            "sub": sub,
            "desc": str(manifest.get("description") or row.get("description") or ""),
            "enabled": bool(row["enabled"]),
            "bundled": bool(row["bundled"]),
            "builtin": False,
            "included": bool(row["bundled"]) and mf.included(manifest),
            "error": bool(problems),
            "problems": problems,
            "loaded": loaded is not None,
            "restart_required": update_restart
            or (host_kinds and (loaded is not None) != (name in self._host_extensions)),
            "version": row["version"] or None,
            "update": updates.get(name),
            "source": row["source"],
            "market": row["market_id"] or None,
            "source_url": row["source_url"] or None,
            "source_commit": row["source_commit"] or None,
            "channels": list(brings.get("channels") or []),
            "has_settings": bool(mf.setting_fields(manifest) or mf.secret_fields(manifest)),
            "needs_configuration": bool(lacking),
            "missing": lacking,
            "brings": brings,
            "sections": sections,
            **mf.page_copy(manifest),
            "path": row["install_path"],
        }

    async def enable(self, name: str) -> dict[str, Any]:
        """Enable a plugin and register its contributions."""
        return await self._set_enabled(name, True)

    async def disable(self, name: str) -> dict[str, Any]:
        """Disable a plugin and deregister its contributions. A sign-in the
        owner has not confirmed is given up, or it would turn it on again."""
        await self._sign_ins.cancel(name)
        return await self._set_enabled(name, False)

    async def _set_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        async with self._lock:
            row = self._require(name)
            async with self.db.transaction() as conn:
                await conn.execute(
                    "UPDATE prakta.plugin_installs SET enabled = %s WHERE name = %s",
                    (enabled, name),
                )
            row["enabled"] = enabled
            self._apply(name)
            await self._sync_host_channels()
        await self._notify()
        return await self._describe(name, await self._market_updates())

    async def reread(self, name: str) -> dict[str, Any]:
        """Look at a plugin's folder again: a new one is listed, switched off;
        one that is on is loaded afresh with what changed."""
        await self._sign_ins.cancel(name)
        async with self._lock:
            self._found.pop(name, None)
            self._unload(name)
        await self.sync_installs()
        await self._sync_host_channels()
        await self._notify()
        return await self.get(name)

    async def reload(self, name: str) -> None:
        """Make the plugin's contributions afresh (a plugin directory's
        modules are imported again)."""
        async with self._lock:
            self._require(name)
            self._unload(name)
            self._apply(name)
            await self._sync_host_channels()

    # ----------------------------------------------------------- connecting

    async def check(self, name: str) -> dict[str, Any]:
        """Whether a plugin, on or off, works as it is set up now: ``{ok,
        text, account, missing}``."""
        self._require(name)
        if problems := self._problems(name):
            return _checked(False, "；".join(problems))
        manifest = self._manifest(name)
        there = set(await self.auth.plugin_secrets(name).keys())
        if lacking := missing(manifest, self._settings.get(name, {}), there):
            titles = {
                str(f.get("key")): str(f.get("title") or f.get("key"))
                for f in (*mf.setting_fields(manifest), *mf.secret_fields(manifest))
            }
            said = "未填写：" + "、".join(titles.get(key, key) for key in lacking)
            return _checked(False, said, missing=lacking)
        context = self.context(name)
        result = await self._ask(name, lambda loaded: run_check(loaded, context))
        return _checked(result.ok, result.text, account=result.account)

    @contextlib.asynccontextmanager
    async def _parts(self, name: str) -> AsyncIterator[Loaded]:
        """The plugin's parts, also those of one that is off. All who ask one
        at the same time share its code, which goes with the last of them."""
        if (loaded := self._loaded.get(name)) is not None:
            yield loaded
            return
        async with self._lock:
            if (loaded := self._borrowed.get(name)) is None:
                made = Made(context=self.context(name), data_dir=self.plugin_data_dir(name))
                loaded = self._borrowed[name] = load(self._found[name], made)
        self._borrowers[name] += 1
        try:
            yield loaded
        finally:
            self._borrowers[name] -= 1
            if not self._borrowers[name]:
                del self._borrowed[name]
                # Turned on meanwhile, it uses the same modules.
                if name not in self._loaded:
                    unload(loaded)

    async def _ask(
        self, name: str, check: Callable[[Loaded], Awaitable[prakta_sdk.Check]]
    ) -> prakta_sdk.Check:
        """A check of the plugin's own, whatever becomes of it."""
        try:
            async with self._parts(name) as loaded:
                result = await asyncio.wait_for(check(loaded), CHECK_TIMEOUT)
        except TimeoutError:
            return prakta_sdk.Check(False, f"{CHECK_TIMEOUT:.0f} 秒内没有响应")
        except Exception as exc:  # noqa: BLE001 -- a plugin may fail in any way
            detail = await self._scrub(name, str(exc) or type(exc).__name__)
            log.warning("plugin %s check failed: %s: %s", name, type(exc).__name__, detail)
            return prakta_sdk.Check(False, detail)
        return replace(result, text=await self._scrub(name, result.text))

    # ------------------------------------------------------------- accounts

    async def accounts(self, name: str) -> list[dict[str, Any]]:
        """The accounts a plugin, on or off, signs in to and how each stands.
        How one stands is unknown while code nobody has let run would have to
        say it."""
        self._require(name)
        entries = [] if self._problems(name) else mf.accounts(self._manifest(name))
        return list(await asyncio.gather(*(self._account(name, entry) for entry in entries)))

    async def account(self, name: str, account: str) -> dict[str, Any]:
        """One of :meth:`accounts`; ``KeyError`` when there is none."""
        return await self._account(name, self._account_entry(name, account))

    async def sign_in(self, name: str, account: str) -> dict[str, Any]:
        """Begin to sign in, or take up what is under way: the account with
        the address the owner has to open. Once they confirmed there, what the
        plugin got is saved, and the plugin turned on when it works."""
        entry = self._account_entry(name, account)
        if problems := self._problems(name):
            raise PluginConflict("；".join(problems))

        async def run(show: prakta_sdk.ShowLink, confirmed: Callable[[], None]) -> tuple[bool, str]:
            try:
                async with self._parts(name) as loaded:
                    given = await loaded.accounts[account][1](self.context(name), show)
                if not isinstance(given, prakta_sdk.SignedIn):
                    raise TypeError(f"sign_in returned {type(given).__name__}, not a SignedIn")
                confirmed()
                values = {**given.settings, **given.secrets}
                if values:
                    await self.update_settings(name, values)
                result = await self.connect(name)
            except Exception as exc:  # noqa: BLE001 -- a plugin may fail in any way
                detail = await self._scrub(name, str(exc) or type(exc).__name__)
                log.warning("plugin %s sign-in failed: %s: %s", name, type(exc).__name__, detail)
                return False, detail
            return bool(result["ok"]), str(result["text"])

        await self._sign_ins.start(name, account, run)
        return await self._account(name, entry)

    async def cancel_sign_in(self, name: str, account: str) -> dict[str, Any]:
        """Stop waiting for the owner to confirm; the account as it stands."""
        entry = self._account_entry(name, account)
        await self._sign_ins.cancel(name, account)
        return await self._account(name, entry)

    def _account_entry(self, name: str, account: str) -> dict[str, Any]:
        self._require(name)
        for entry in mf.accounts(self._manifest(name)):
            if entry["name"] == account:
                return entry
        raise KeyError(f"plugin {name!r} has no account {account!r}")

    async def _account(self, name: str, entry: dict[str, Any]) -> dict[str, Any]:
        under_way = self._sign_ins.of(name, entry["name"])
        view = {
            "name": entry["name"],
            "title": entry["title"],
            "description": str(entry.get("description") or ""),
            "action": str(entry.get("action") or "登录"),
            "sign_in": under_way.view() if under_way is not None else None,
        }
        waiting = under_way is not None and under_way.state in ("starting", "waiting")
        row = self._require(name)
        # While it waits this is asked again and again.
        if waiting or not (row["bundled"] or row["enabled"]):
            return {**view, "ok": False, "account": None, "text": "", "incomplete": False}
        context = self.context(name)
        result = await self._ask(name, lambda got: check_account(got, entry["name"], context))
        return {
            **view,
            "ok": result.ok,
            "account": result.account or None,
            "text": result.text,
            "incomplete": result.ok and result.incomplete,
        }

    async def stop(self) -> None:
        """Give up the sign-ins under way."""
        await self._sign_ins.close()

    async def connect(self, name: str) -> dict[str, Any]:
        """:meth:`check` a plugin and turn it on when it works; the result has
        the ``plugin`` too. One that is on already stays on."""
        result = await self.check(name)
        if result["ok"] and not self._require(name)["enabled"]:
            await self.enable(name)
            if problems := self._problems(name):
                result = _checked(False, "；".join(problems))
        return {**result, "plugin": await self._describe(name, await self._market_updates())}

    async def found(self) -> list[dict[str, Any]]:
        """What is off and would work right away, because somebody is signed in
        on the main machine; each as :meth:`connect` answers. Only what came
        with Prakta: nobody has let the code of other folders run yet."""

        async def look(name: str) -> dict[str, Any] | None:
            result = await asyncio.wait_for(self.check(name), LOOK_TIMEOUT)
            engine = name in self._found and self._found[name].brings().get("workers")
            if not (result["ok"] and (result["account"] or engine)):
                return None
            return {**result, "plugin": await self._describe(name, {})}

        off = [
            name
            for name, found in self._found.items()
            if self._rows[name]["bundled"]
            and not self._rows[name]["enabled"]
            and not found.problems
            and (
                mf.check_target(found.manifest)
                or mf.accounts(found.manifest)
                or found.brings().get("workers")
            )
        ]
        looked = await asyncio.gather(*(look(name) for name in off), return_exceptions=True)
        for name, result in zip(off, looked, strict=True):
            if isinstance(result, Exception):
                log.warning("plugin %s could not be looked at: %r", name, result)
        return [r for r in looked if isinstance(r, dict)]

    def guide(self, name: str) -> str:
        """What its author tells the main Bot about setting it up."""
        found, file = self._found.get(name), mf.guide_file(self._manifest(name))
        if found is None or found.root is None or not file:
            return ""
        path = (found.root / file).resolve()
        if not path.is_relative_to(found.root.resolve()) or not path.is_file():
            return ""
        return path.read_text("utf-8", "replace")

    # ------------------------------------------------------------- settings

    async def settings(self, name: str) -> dict[str, Any]:
        """``PluginSettings``: resolved values (manifest defaults over stored
        values), the names of the secrets that are set, and the fields."""
        self._require(name)
        manifest = self._manifest(name)
        return {
            "values": dict(self._settings.get(name, {})),
            "secrets_configured": await self.auth.plugin_secrets(name).keys(),
            "fields": mf.setting_fields(manifest),
            "secret_fields": mf.secret_fields(manifest),
        }

    async def update_settings(self, name: str, values: Mapping[str, Any]) -> dict[str, Any]:
        """Validate and persist settings and secrets in one write, then reload
        the plugin. ``None`` resets a setting; an empty secret deletes it.
        Raises :class:`InvalidSettings` (a ``ValueError``) naming bad keys."""
        self._require(name)
        new_settings, new_secrets = split(self._manifest(name), values)
        async with self._lock, self.db.transaction() as conn:
            for key, value in new_settings.items():
                if value is None:
                    await conn.execute(
                        "DELETE FROM prakta.plugin_settings WHERE plugin_name = %s AND key = %s",
                        (name, key),
                    )
                else:
                    await conn.execute(
                        "INSERT INTO prakta.plugin_settings (plugin_name, key, value) "
                        "VALUES (%s, %s, %s) ON CONFLICT (plugin_name, key) "
                        "DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                        (name, key, Jsonb(value)),
                    )
            await self._refresh(conn)
        accessor = self.auth.plugin_secrets(name)
        for key, value in new_secrets.items():
            if value:
                await accessor.set(key, value)
            else:
                await accessor.delete(key)
        log.info("plugin %s settings changed: %s", name, sorted(values))
        await self.reload(name)
        await self._notify()
        return await self.settings(name)

    def field_keys(self, name: str, keys: Sequence[str]) -> list[str]:
        """``keys`` when each is a setting or secret of the plugin, else
        ``ValueError`` naming those it has."""
        if name not in self._rows:
            raise ValueError(f"no plugin {name!r}")
        manifest = self._manifest(name)
        known = [str(f["key"]) for f in (*mf.setting_fields(manifest), *mf.secret_fields(manifest))]
        if not keys or set(keys) - set(known):
            raise ValueError(f"the settings and secrets of {name} are: {', '.join(known)}")
        return list(keys)

    async def secret_digests(self, name: str) -> dict[str, str]:
        """:meth:`prakta.auth.PluginSecrets.digests` of a plugin."""
        self._require(name)
        return await self.auth.plugin_secrets(name).digests()

    async def set_secret(self, name: str, key: str, value: str) -> None:
        """Store one declared secret in the secrets file."""
        await self.update_settings(name, {key: value})

    async def secret(self, name: str, key: str) -> str:
        """A plugin secret, or ``""`` (for code acting for the plugin)."""
        self._require(name)
        return await self.auth.plugin_secrets(name).get(key)

    def context(
        self,
        name: str,
        *,
        machine: prakta_sdk.Machine | None = None,
        messenger: Callable[[str, str], Awaitable[None]] | None = None,
        bot_id: str = "",
        task_id: str = "",
        caller: Literal["", "owner", "bot"] = "",
    ) -> prakta_sdk.PluginContext:
        """The :class:`prakta_sdk.PluginContext` for a plugin: its resolved
        settings (with ``bot_id``'s own values over them), its secrets
        (``auth.plugin_secrets``), its data dir, the shared skills
        directories, ``machine`` (default: the main machine when connected)
        and ``messenger`` (a scheduled job's run only)."""
        self._require(name)
        data_dir = self.plugin_data_dir(name)
        data_dir.mkdir(parents=True, exist_ok=True)
        return prakta_sdk.PluginContext(
            name=name,
            settings=self._settings_for(name, bot_id),
            secrets=self.auth.plugin_secrets(name),
            data_dir=str(data_dir),
            log=logging.getLogger(f"prakta.plugin.{name}"),
            machine=machine or self._machine(),
            messenger=messenger,
            skills=self.skill_dirs,
            bot_id=bot_id,
            task_id=task_id,
            caller=caller,
            reporter=lambda event, key, text, data: self._report(name, event, key, text, data),
            bot_list=self._bots,
            model_list=self._models,
        )

    def _settings_for(self, name: str, bot_id: str) -> dict[str, Any]:
        values = dict(self._settings.get(name, {}))
        if bot_id:
            own = self.grants.values(bot_id, name)
            scoped = {
                f.get("key") for f in mf.setting_fields(self._manifest(name))
                if f.get("scope") == "bot"
            }  # fmt: skip
            values.update({k: v for k, v in own.items() if k in scoped})
        return values

    def plugin_skill_dirs(self) -> dict[str, str]:
        """Each enabled, sound plugin's ``skills/`` folder -> plugin name."""
        out = {}
        for name in sorted(self._rows):
            found = self._found.get(name)
            if not self._rows[name].get("enabled") or found is None or found.problems:
                continue
            if found.root is not None and (found.root / "skills").is_dir():
                out[str(found.root / "skills")] = name
        return out

    def skill_dirs(self) -> list[str]:
        """Every shared skills directory workers get: the plugins' folders,
        then the data dir's ``skills/``."""
        return [*self.plugin_skill_dirs(), str(self.data_dir / "skills")]

    async def mcp_servers(self) -> dict[str, dict[str, Any]]:
        """MCP servers declared as objects in enabled, sound plugins'
        ``brings.mcp``, merged into every agent's MCP plugin. Bare string
        entries are display-only. ``{"secret": KEY}`` values resolve through
        the plugin's secret namespace. The internal ``plugin`` and
        ``audience`` markers are consumed by the noeta host, never passed to
        noeta or the model; undeclared audiences fail closed as
        owner-only."""
        out: dict[str, dict[str, Any]] = {}
        for name in sorted(self._rows):
            row = self._rows[name]
            found = self._found.get(name)
            if not row.get("enabled") or found is None or found.problems:
                continue
            entries = (self._manifest(name).get("brings") or {}).get("mcp") or []
            accessor = self.auth.plugin_secrets(name)
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                audience = entry.get("audience", "owner")
                server = {k: v for k, v in entry.items() if k not in ("name", "audience")}
                server["plugin"] = name
                if audience == "all":
                    server["audience"] = "all"
                server_name = str(entry.get("name") or "")
                for key in ("env", "headers"):
                    resolved = await self._resolve_mcp_refs(server.get(key), accessor)
                    if resolved:
                        server[key] = resolved
                    else:
                        server.pop(key, None)
                if server_name:
                    out[server_name] = server
        return out

    async def _resolve_mcp_refs(self, value: Any, accessor: Any) -> dict[str, str] | None:
        if not isinstance(value, dict):
            return None
        resolved: dict[str, str] = {}
        for key, item in value.items():
            if isinstance(item, dict) and set(item) == {"secret"}:
                resolved[str(key)] = await accessor.get(str(item["secret"])) or ""
            else:
                resolved[str(key)] = str(item)
        return resolved

    async def _scrub(self, name: str, text: str) -> str:
        accessor = self.auth.plugin_secrets(name)
        for key in await accessor.keys():
            value = await accessor.get(key)
            if value:
                text = text.replace(value, "***")
        return text

    # ---------------------------------------------------------------- kinds

    def _active(self, kind: str) -> dict[str, tuple[str, str, Any]]:
        """id -> (plugin, name, object) for enabled, loaded plugins. A name
        two plugins share is qualified as ``plugin:name`` for the second."""
        out: dict[str, tuple[str, str, Any]] = {}
        for plugin in sorted(self._loaded):
            if not self._rows.get(plugin, {}).get("enabled"):
                continue
            for item, obj in sorted(self._loaded[plugin].get(kind).items()):
                key = item if item not in out else f"{plugin}:{item}"
                out[key] = (plugin, item, obj)
        return out

    async def _shape(
        self, plugin: str, what: str, run: Awaitable[Any], timeout: float = DATA_TIMEOUT
    ) -> Any:
        try:
            value = await asyncio.wait_for(run, timeout)
        except Exception as exc:  # noqa: BLE001 -- a plugin may fail in any way
            message = await self._scrub(plugin, str(exc) or type(exc).__name__)
            log.warning("plugin %s %s failed: %s: %s", plugin, what, type(exc).__name__, message)
            raise ViewFailed(message) from None
        try:
            return await asyncio.to_thread(shape_json, value, plugin)
        except Exception as exc:  # noqa: BLE001 -- a plugin may return anything
            problem = await self._scrub(plugin, str(exc) or type(exc).__name__)
            log.warning("plugin %s %s cannot be drawn: %s", plugin, what, problem)
            raise ViewFailed("返回的内容无法显示") from None

    def _declared(self, kind: str) -> dict[str, tuple[str, dict[str, Any], Any]]:
        """``<plugin>.<name>`` -> (plugin, its manifest entry, its function)
        for what active plugins declare."""
        out: dict[str, tuple[str, dict[str, Any], Any]] = {}
        for plugin in sorted(self._loaded):
            if not self._rows.get(plugin, {}).get("enabled"):
                continue
            functions = self._loaded[plugin].get(kind)
            for entry in mf.entries(self._manifest(plugin), kind):
                if kind == "events" or entry["name"] in functions:
                    key = f"{plugin}.{entry['name']}"
                    out[key] = (plugin, entry, functions.get(entry["name"]))
        return out

    def _view_descriptor(self, view_id: str, plugin: str, entry: dict[str, Any]) -> dict[str, Any]:
        manifest = self._manifest(plugin)
        return {
            "id": view_id,
            "title": str(entry["title"]),
            "icon": str(entry.get("icon") or manifest.get("icon") or "") or None,
            "plugin_id": plugin,
            "plugin_name": str(manifest.get("title") or plugin),
            "places": list(entry.get("places") or []),
            "needs": entry.get("needs"),
        }

    async def views(
        self, place: str | None = None, *, target: prakta_sdk.ViewTarget | None = None
    ) -> list[dict[str, Any]]:
        """Descriptors of the active views shown at ``place``; with a
        ``target`` only those it has what they need for, and whose plugin its
        Bot uses."""
        return [
            self._view_descriptor(key, plugin, entry)
            for key, (plugin, entry, _run) in self._declared("views").items()
            if (place is None or place in (entry.get("places") or []))
            and (target is None or self._fits(plugin, entry, target))
        ]

    def _fits(self, plugin: str, entry: dict[str, Any], target: prakta_sdk.ViewTarget) -> bool:
        if target.bot_id and not self.grants.uses(target.bot_id, plugin):
            return False
        needs = entry.get("needs")
        return (needs != "branch" or bool(target.path)) and (
            needs != "chat" or bool(target.channel)
        )

    async def view_data(self, view_id: str, target: prakta_sdk.ViewTarget) -> dict[str, Any]:
        """One view: its descriptor and its shape as JSON, with ``error`` and
        an empty shape when it fails. ``KeyError`` when there is no such view,
        ``ValueError`` when it is not for ``target``."""
        plugin, entry, run = self._declared("views")[view_id]
        if target.place not in (entry.get("places") or []) or not self._fits(plugin, entry, target):
            raise ValueError(f"view {view_id!r} is not shown there")
        ctx = self.context(plugin, bot_id=target.bot_id, task_id=target.task_id)
        view = self._view_descriptor(view_id, plugin, entry)
        try:
            data = await self._shape(plugin, f"view {entry['name']}", run(ctx, target))
        except ViewFailed as exc:
            return {**view, "data": prakta_sdk.to_json(prakta_sdk.Markdown("")), "error": str(exc)}
        return {**view, "data": data}

    # -------------------------------------------------------------- actions

    def actions(self) -> list[PluginAction]:
        """What the active plugins can do."""
        out = []
        for key, (plugin, entry, _run) in self._declared("actions").items():
            manifest = self._manifest(plugin)
            out.append(
                PluginAction(
                    id=key,
                    plugin=plugin,
                    name=entry["name"],
                    title=str(entry["title"]),
                    description=str(entry.get("description") or ""),
                    icon=str(manifest.get("icon") or ""),
                    input=tuple(entry.get("input") or ()),
                    by=tuple(entry.get("by") or ("owner", "bot")),
                    ask=bool(entry.get("ask")),
                    audience=str(entry.get("audience") or "owner"),
                )
            )
        return out

    def action(self, action_id: str) -> PluginAction:
        found = next((a for a in self.actions() if a.id == action_id), None)
        if found is None:
            raise KeyError(f"no action {action_id!r}")
        return found

    def action_mode(self, agent_id: str, action: PluginAction) -> Mode:
        """Whether ``agent_id`` may start ``action``, and whether the owner
        is asked first."""
        if "bot" not in action.by:
            return "off"
        default: Mode = "ask" if action.ask else "allow"
        return self.grants.mode(agent_id, action.plugin, action.name, default)

    def check_action_input(self, action: PluginAction, values: Mapping[str, Any]) -> dict[str, Any]:
        """``values`` with defaults filled in, or :class:`InvalidSettings`."""
        return check_input(action.input, values)

    async def run_action(
        self,
        action_id: str,
        values: Mapping[str, Any],
        *,
        caller: Literal["owner", "bot"],
        bot_id: str = "",
        task_id: str = "",
        run_id: str = "",
    ) -> dict[str, Any]:
        """Run an action now and record it; returns the run. Whether the
        caller may, and whether the owner had to be asked, is decided before.
        A second run under the same ``run_id`` returns the first one's
        record. Raises :class:`ActionFailed` when the plugin does."""
        action = self.action(action_id)
        checked = self.check_action_input(action, values)
        run_id = run_id or f"act-{uuid.uuid4().hex[:12]}"
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "INSERT INTO prakta.action_runs "
                "(id, plugin, action, input, caller, agent_id, session_id, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, 'running') ON CONFLICT (id) DO NOTHING",
                (run_id, action.plugin, action.name, Jsonb(checked), caller, bot_id, task_id),
            )
            if cursor.rowcount == 0:
                return (await self._action_runs(conn, "id = %s", run_id))[0]
        function = self._declared("actions")[action_id][2]
        context = self.context(action.plugin, bot_id=bot_id, task_id=task_id, caller=caller)
        shape = None
        try:
            result = await asyncio.wait_for(function(context, checked), ACTION_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 -- the plugin's failure is recorded and passed on
            text = await self._scrub(action.plugin, str(exc) or type(exc).__name__)
            status = "failed"
            log.warning("plugin %s action %s failed: %s", action.plugin, action.name, text)
        else:
            text, status = said(result), "done"
            try:
                shape = await asyncio.to_thread(result_shape, result, action.plugin)
            except Exception as exc:  # noqa: BLE001 -- a plugin may return anything
                # Not a failure: what was done must not be done again.
                problem = await self._scrub(action.plugin, str(exc) or type(exc).__name__)
                log.warning(
                    "plugin %s action %s returned nothing to draw: %s",
                    action.plugin,
                    action.name,
                    problem,
                )
        text = text.replace("\0", "").encode("utf-8", "replace").decode()
        try:
            run = await self._end_action(run_id, status, text, shape)
        except DataError as exc:
            log.warning("plugin %s action %s: %s", action.plugin, action.name, exc)
            run = await self._end_action(run_id, status, text, None)
        if status == "failed":
            raise ActionFailed(text)
        return run

    async def _end_action(self, run_id: str, status: str, text: str, shape: Any) -> dict[str, Any]:
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.action_runs SET status = %s, text = %s, shape = %s, "
                "finished_at = now() WHERE id = %s",
                (status, text, None if shape is None else Jsonb(shape), run_id),
            )
            return (await self._action_runs(conn, "id = %s", run_id))[0]

    async def _action_runs(
        self, conn: AsyncConnection[Any], where: str, value: str
    ) -> list[dict[str, Any]]:
        rows = await _rows(
            conn, f"SELECT * FROM prakta.action_runs WHERE {where} ORDER BY created_at", (value,)
        )
        declared = {(a.plugin, a.name): a.title for a in self.actions()}
        return [
            {
                "id": r["id"],
                "action_id": f"{r['plugin']}.{r['action']}",
                "title": declared.get((r["plugin"], r["action"]), r["action"]),
                "plugin_id": r["plugin"],
                "input": r["input"],
                "caller": r["caller"],
                "status": r["status"],
                "text": r["text"],
                "shape": r["shape"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]

    async def action_runs(self, session_id: str) -> list[dict[str, Any]]:
        """What plugins' actions did in one conversation, oldest first."""
        async with self.db.transaction() as conn:
            return await self._action_runs(conn, "session_id = %s", session_id)

    # --------------------------------------------------------------- events

    def events(self) -> list[dict[str, Any]]:
        """What the active plugins can report."""
        return [
            {
                "id": key,
                "plugin_id": plugin,
                "plugin_name": str(self._manifest(plugin).get("title") or plugin),
                "icon": str(self._manifest(plugin).get("icon") or "") or None,
                "title": str(entry["title"]),
                "description": str(entry.get("description") or ""),
                "data": dict(entry.get("data") or {}),
            }
            for key, (plugin, entry, _run) in self._declared("events").items()
        ]

    def on_event(self, callback: Callable[[PluginEvent], Awaitable[None]]) -> None:
        """Call ``callback`` once for every new occurrence a plugin reports."""
        self._event_listeners.append(callback)

    async def _report(
        self, plugin: str, event: str, key: str, text: str, data: Mapping[str, Any]
    ) -> None:
        if f"{plugin}.{event}" not in self._declared("events"):
            raise ValueError(f"the manifest of {plugin!r} declares no event {event!r}")
        if not key:
            raise ValueError("an event needs the key of what happened")
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "INSERT INTO prakta.plugin_events (plugin, event, key, text, data) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (plugin, event, key, text, Jsonb(dict(data))),
            )
            if cursor.rowcount == 0:
                return
        happened = PluginEvent(plugin=plugin, event=event, key=key, text=text, data=dict(data))
        for callback in list(self._event_listeners):
            try:
                await callback(happened)
            except Exception:
                log.exception("a listener failed on %s.%s", plugin, event)

    # ---------------------------------------------------- models and openers

    async def model_inputs(self) -> dict[str, tuple[str, Any]]:
        """What every active model source would be read with: another value
        means another answer can be expected."""
        return {
            key: (await self._given(plugin), run)
            for key, (plugin, _entry, run) in self._declared("models").items()
        }

    async def _given(self, plugin: str) -> str:
        """A digest of the plugin's settings and secrets."""
        secrets = self.auth.plugin_secrets(plugin)
        held = {key: await secrets.get(key) for key in sorted(await secrets.keys())}
        text = json.dumps([self._settings.get(plugin, {}), held], sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()

    async def model_sources(self) -> list[PluginModels]:
        """Every active model source with what it has right now."""

        async def read(plugin: str, entry: dict[str, Any], run: Any) -> PluginModels:
            manifest = self._manifest(plugin)
            out = PluginModels(
                plugin=plugin,
                name=entry["name"],
                title=str(entry.get("title") or manifest.get("title") or plugin),
                icon=str(manifest.get("icon") or ""),
            )
            out = replace(out, given=await self._given(plugin))
            secrets_set = set(await self.auth.plugin_secrets(plugin).keys())
            if missing(manifest, self._settings.get(plugin, {}), secrets_set):
                return replace(out, error="未配置")
            try:
                source = await asyncio.wait_for(run(self.context(plugin)), DATA_TIMEOUT)
                return replace(out, source=checked_source(source))
            except Exception as exc:  # noqa: BLE001 -- a source that is down is listed as such
                detail = str(exc) or type(exc).__name__
                return replace(out, error=await self._scrub(plugin, detail))

        return list(await asyncio.gather(*(read(*v) for v in self._declared("models").values())))

    def openers(self) -> list[dict[str, Any]]:
        """``{id, title, plugin_id, extensions}`` of every active opener."""
        return [
            {
                "id": key,
                "title": str(entry["title"]),
                "plugin_id": plugin,
                "extensions": list(entry.get("extensions") or []),
            }
            for key, (plugin, entry, _run) in self._declared("openers").items()
        ]

    async def open_file(self, opener_id: str, file: prakta_sdk.OpenedFile) -> Any:
        """The shape an opener makes of ``file``, as JSON; ``ViewFailed`` when it cannot."""
        plugin, entry, run = self._declared("openers")[opener_id]
        return await self._shape(
            plugin, f"opener {entry['name']}", run(self.context(plugin), file), OPEN_TIMEOUT
        )

    # ------------------------------------------------------ a Bot's plugins

    def bot_uses_worker(self, agent_id: str, worker: str) -> bool:
        """Whether a Bot may start the engine ``worker``."""
        return all(
            self.grants.uses(agent_id, plugin)
            for plugin, name, _worker in self._active("workers").values()
            if name == worker
        )

    def _concerns_bots(self, plugin: str) -> bool:
        """Whether there is anything about the plugin a Bot can use."""
        manifest = self._manifest(plugin)
        brings = manifest.get("brings") or {}
        found = self._found.get(plugin)
        return bool(
            any("bot" in a.by for a in self.actions() if a.plugin == plugin)
            or any(f.get("scope") == "bot" for f in mf.setting_fields(manifest))
            or brings.get("mcp")
            or self._loaded[plugin].get("workers")
            or self._loaded[plugin].get("extensions")
            or (found is not None and found.root is not None and (found.root / "skills").is_dir())
        )

    def bot_plugins(self, agent_id: str) -> list[dict[str, Any]]:
        """What a Bot may use of every active plugin that has something for
        Bots: the plugin's switch, each action's mode and its own fields."""
        out = []
        for plugin in sorted(self._loaded):
            if not self._rows.get(plugin, {}).get("enabled") or not self._concerns_bots(plugin):
                continue
            manifest = self._manifest(plugin)
            fields = [f for f in mf.setting_fields(manifest) if f.get("scope") == "bot"]
            values = self._settings_for(plugin, agent_id)
            out.append(
                {
                    "plugin_id": plugin,
                    "name": str(manifest.get("title") or plugin),
                    "icon": str(manifest.get("icon") or "") or None,
                    "desc": str(manifest.get("description") or ""),
                    "on": self.grants.uses(agent_id, plugin),
                    "engine": bool(self._loaded[plugin].get("workers")),
                    "actions": [
                        {
                            "id": a.id,
                            "title": a.title,
                            "mode": self.grants.mode(
                                agent_id, plugin, a.name, "ask" if a.ask else "allow"
                            ),
                        }
                        for a in self.actions()
                        if a.plugin == plugin and "bot" in a.by
                    ],
                    "fields": fields,
                    "values": {f["key"]: values.get(f["key"]) for f in fields},
                }
            )
        return out

    def bot_actions(self, plugin: str) -> dict[str, str]:
        """What a Bot can do with a plugin, on or off, also one whose manifest
        is refused: action name -> title."""
        out = {}
        for entry in mf.entries(self._manifest(plugin), "actions"):
            by = entry.get("by")
            if not isinstance(by, list) or not by or "bot" in by:
                out[entry["name"]] = str(entry.get("title") or entry["name"])
        return out

    def bot_choices(self, agent_id: str) -> list[dict[str, Any]]:
        """What the owner chose for a Bot, of plugins that are off as well:
        ``{plugin_id, name, on, actions: {name: mode}, values: {key: value}}``."""
        out = []
        for plugin in sorted(self._rows):
            on = self.grants.uses(agent_id, plugin)
            picked = {a: self.grants.picked(agent_id, plugin, a) for a in self.bot_actions(plugin)}
            actions = {name: mode for name, mode in picked.items() if mode}
            values = self.grants.values(agent_id, plugin)
            if on and not actions and not values:
                continue
            name = str(self._manifest(plugin).get("title") or plugin)
            row = {"plugin_id": plugin, "name": name, "on": on}
            out.append({**row, "actions": actions, "values": values})
        return out

    async def set_bot_plugin(
        self,
        agent_id: str,
        plugin: str,
        *,
        on: bool | None = None,
        actions: Mapping[str, Mode | None] | None = None,
        values: Mapping[str, Any] | None = None,
    ) -> None:
        """Change what a Bot may use of ``plugin``; only what is given
        changes. Takes effect from the Bot's next message."""
        self._require(plugin)
        known = self.bot_actions(plugin)
        for name in actions or {}:
            if name not in known:
                raise KeyError(f"no action {plugin}.{name}")
        own, _ = split(self._manifest(plugin), values or {}, for_bot=True)
        if on is not None:
            await self.grants.set_mode(agent_id, plugin, "", None if on else "off")
        for name, mode in (actions or {}).items():
            await self.grants.set_mode(agent_id, plugin, name, mode)
        if own:
            await self.grants.set_values(agent_id, plugin, own)
        await self._notify()

    async def set_bot_skill(self, agent_id: str, skill: str, on: bool) -> None:
        """Give or take one skill, by its name in the Bot's list, from the
        Bot's next message on."""
        await self.grants.set_skill(agent_id, skill, on)
        await self._notify()

    async def jobs(self) -> list[PluginJob]:
        """Active job contributions for schedule registration."""
        return [
            PluginJob(
                plugin=plugin,
                name=item,
                title=getattr(job, "title", "") or item,
                default_schedule=getattr(job, "default_schedule", "") or "",
                job=job,
            )
            for plugin, item, job in self._active("jobs").values()
        ]

    def job(self, plugin: str, name: str) -> prakta_sdk.Job | None:
        """The active job ``name`` of ``plugin``, or ``None``."""
        loaded = self._loaded.get(plugin)
        if loaded is None or not self._rows.get(plugin, {}).get("enabled"):
            return None
        return loaded.get("jobs").get(name)

    async def workers(self) -> list[PluginWorker]:
        """Active worker contributions (for the workers block)."""
        return [
            PluginWorker(plugin=plugin, name=item, worker=worker)
            for plugin, item, worker in self._active("workers").values()
        ]

    async def channels(self) -> list[PluginChannel]:
        """The channels that run (for routing's outbound sends)."""
        return [
            PluginChannel(plugin=plugin, name=item, channel=channel)
            for plugin, item, channel in self._active("channels").values()
            if channel in self._wanted
        ]

    # --------------------------------------------------------------- market

    def _market_out(self, row: dict[str, Any]) -> dict[str, Any]:
        entries = row.get("entries") or []
        return {
            "id": row["id"],
            "name": row["name"],
            "repo": row["url"],
            "url": row["url"],
            "default_branch": row["branch"],
            "entries_count": len(entries),
            "head_commit": row["head_commit"] or None,
            "last_synced_at": row["last_synced_at"].isoformat() if row["last_synced_at"] else None,
            "error": row["error"] or None,
        }

    async def _markets(self) -> list[dict[str, Any]]:
        async with self.db.transaction() as conn:
            return await _rows(conn, "SELECT * FROM prakta.markets ORDER BY created_at, id")

    async def list_markets(self) -> list[dict[str, Any]]:
        """Market sources (``MarketSource``) with their sync state."""
        return [self._market_out(row) for row in await self._markets()]

    async def add_market(self, url: str, *, branch: str = "main") -> dict[str, Any]:
        """Add a marketplace git repo and read its entries. Raises
        :class:`MarketError` when it cannot be read and
        :class:`PluginConflict` when a market of that name exists."""
        url = market.check_url(url)
        listing = await market.read_market(url, branch)
        market_id = _slug(listing.name) or _slug(Path(url.rstrip("/")).name.removesuffix(".git"))
        if not market_id:
            raise MarketError(f"{url}: cannot name this market")
        async with self.db.transaction() as conn:
            taken = await _rows(conn, "SELECT id FROM prakta.markets WHERE id = %s", (market_id,))
            if taken:
                raise PluginConflict(f"a market named {market_id!r} is already added")
            rows = await _rows(
                conn,
                "INSERT INTO prakta.markets (id, name, url, branch, entries, head_commit, "
                "last_synced_at) VALUES (%s, %s, %s, %s, %s, %s, now()) RETURNING *",
                (
                    market_id,
                    listing.name or market_id,
                    url,
                    branch,
                    Jsonb(listing.entries),
                    listing.commit,
                ),
            )
        return self._market_out(rows[0])

    async def remove_market(self, market_id: str) -> None:
        """Forget a market; plugins installed from it stay installed."""
        async with self.db.transaction() as conn:
            cursor = await conn.execute("DELETE FROM prakta.markets WHERE id = %s", (market_id,))
            if cursor.rowcount == 0:
                raise KeyError(f"no market {market_id!r}")

    async def sync_market(self, market_id: str) -> list[dict[str, Any]]:
        """Read the market's ``marketplace.json`` at the tip of its branch
        again; returns its entries. A failure is recorded on the source."""
        row = next((r for r in await self._markets() if r["id"] == market_id), None)
        if row is None:
            raise KeyError(f"no market {market_id!r}")
        try:
            listing = await market.read_market(row["url"], row["branch"])
        except MarketError as exc:
            async with self.db.transaction() as conn:
                await conn.execute(
                    "UPDATE prakta.markets SET error = %s WHERE id = %s", (str(exc), market_id)
                )
            raise
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.markets SET entries = %s, head_commit = %s, error = '', "
                "last_synced_at = now() WHERE id = %s",
                (Jsonb(listing.entries), listing.commit, market_id),
            )
        return await self.list_market_entries(source=market_id)

    def _entry_out(self, market_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": f"{market_id}:{entry['name']}",
            "plugin": entry["name"],
            "kind": entry.get("kind") or "capability",
            "icon": entry.get("icon") or "",
            "name": entry.get("title") or entry["name"],
            "desc": entry.get("description") or "",
            "source": market_id,
            "version": entry.get("version") or "",
            "source_commit": entry.get("commit") or "",
            "needs": list(entry.get("needs") or []),
            "brings": dict(entry.get("brings") or {}),
            "gives": list(entry.get("gives") or []),
            "installed": entry["name"] in self._rows,
            "error": entry.get("error") or None,
            **mf.page_copy(entry.get("manifest") or {}),
        }

    async def list_market_entries(
        self, *, source: str | None = None, kind: str | None = None, q: str | None = None
    ) -> list[dict[str, Any]]:
        """Every market entry (``MarketEntry``) with its ``installed`` flag;
        the ones not installed come first."""
        out = []
        for row in await self._markets():
            if source and row["id"] != source:
                continue
            for entry in row.get("entries") or []:
                item = self._entry_out(row["id"], entry)
                if kind and item["kind"] != kind:
                    continue
                if q and q.lower() not in f"{item['plugin']} {item['name']} {item['desc']}".lower():
                    continue
                out.append(item)
        return sorted(out, key=lambda e: e["installed"])

    async def market_entry(self, entry_id: str) -> dict[str, Any]:
        """One market entry by its ``<market>:<plugin>`` id."""
        market_id, entry = await self._entry(entry_id)
        return self._entry_out(market_id, entry)

    async def _entry(self, entry_id: str) -> tuple[str, dict[str, Any]]:
        market_id, _, name = entry_id.partition(":")
        for row in await self._markets():
            if row["id"] != market_id:
                continue
            for entry in row.get("entries") or []:
                if entry.get("name") == name:
                    return market_id, entry
        raise KeyError(f"no market entry {entry_id!r}")

    async def _market_updates(self) -> dict[str, dict[str, Any]]:
        """Plugin -> ``PluginUpdate`` for market installs whose market (as
        last read) pins another commit."""
        wanted = {
            name: row
            for name, row in self._rows.items()
            if row["source"] == "market" and row["market_id"]
        }
        if not wanted:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for market_row in await self._markets():
            for entry in market_row.get("entries") or []:
                row = wanted.get(entry.get("name"))
                if row is None or row["market_id"] != market_row["id"]:
                    continue
                commit = entry.get("commit") or ""
                if commit and commit != row["source_commit"]:
                    note = self._notes.get(row["name"])
                    failure = self._update_errors.get(row["name"])
                    if failure is not None:
                        problem, restart = failure
                        message = f"update failed; the previous version was restored: {problem}"
                        if restart:
                            message += (
                                " The failed version was imported; restart the service "
                                "to clear possible in-process side effects."
                            )
                        note = "\n".join(part for part in (note, message) if part)
                    update: dict[str, Any] = {
                        "version": entry.get("version") or commit[:7],
                        "commit": commit,
                        "note": note,
                    }
                    if isinstance(entry.get("gives"), list):
                        # Absent for a market last read before entries carried
                        # it; the shell then asks the market again instead of
                        # showing the installed version's declarations.
                        update["gives"] = entry["gives"]
                    out[row["name"]] = update
        return out

    async def install(self, entry_id: str) -> dict[str, Any]:
        """Install a market entry: copy its directory at the pinned commit
        into ``plugins/<name>/`` (no hooks, scripts or dependency installs),
        then enable and load it. Returns ``InstallResult``."""
        market_id, entry = await self._entry(entry_id)
        if entry.get("error"):
            raise MarketError(f"{entry['name']}: {entry['error']}")
        name = entry["name"]
        async with self._lock:
            target = self.plugins_dir / name
            if name in self._rows or name in self._found or target.exists():
                raise PluginConflict(f"a plugin named {name!r} is already installed")
            await market.fetch(entry["url"], entry["commit"], entry["subdir"], target)
            await self._adopt(
                name,
                url=entry["url"],
                commit=entry["commit"],
                subdir=entry["subdir"],
                market=market_id,
            )
        await self._notify()
        plugin = await self._describe(name, await self._market_updates())
        return {
            "plugin": plugin,
            "needs_configuration": plugin["needs_configuration"],
            "message": None,
        }

    async def _adopt(self, name: str, **source: str) -> None:
        """Register the plugin directory ``name`` as a market install and load it."""
        found = next((f for f in from_directory(self.plugins_dir) if f.name == name), None)
        if found is None:
            raise MarketError(f"{name}: the fetched directory is not a plugin")
        async with self.db.transaction() as conn:
            await self._upsert(conn, found, source="market", **source)
            await self._refresh(conn)
        self._found[name] = found
        self._unload(name)
        self._apply(name)
        await self._sync_host_channels()

    async def check_update(self, name: str) -> dict[str, Any]:
        """Read the plugin's market again and say what an update would change:
        ``{current_version, current_commit, update}`` where ``update`` carries
        the new version and commit, the commit log and git's diffstat."""
        row = self._require(name)
        current = {
            "current_version": row["version"] or None,
            "current_commit": row["source_commit"] or None,
            "update": None,
        }
        if row["source"] != "market" or not row["market_id"]:
            return current
        await self.sync_market(row["market_id"])
        _, entry = await self._entry(f"{row['market_id']}:{name}")
        commit = entry.get("commit") or ""
        if not commit or commit == row["source_commit"]:
            self._notes.pop(name, None)
            return current
        changed = await market.changes(
            entry["url"], row["source_commit"], commit, entry.get("subdir") or ""
        )
        note = "\n".join(c["subject"] for c in changed["log"]) or None
        if note:
            self._notes[name] = note
        current["update"] = {
            "version": entry.get("version") or commit[:7],
            "commit": commit,
            "note": note,
            "log": changed["log"],
            "diffstat": changed["diffstat"],
            # Extra information for the trust confirmation; the existing
            # check-update response allows additional properties.
            "gives": entry.get("gives") or [],
        }
        return current

    async def update(self, name: str) -> dict[str, Any]:
        """Install the commit the plugin's market pins now (the owner clicked
        update after :meth:`check_update`); a no-op when it is current.

        The old directory stays in place until the fetched manifest validates.
        A load failure moves the new directory aside, restores the old one and
        loads it again. The returned descriptor reports both the still-loaded
        old version and the failed update's actual problem. Import side effects
        from the attempted new modules may survive the rollback, so the
        descriptor also asks for a restart in that case.
        """
        row = self._require(name)
        if row["source"] != "market" or not row["market_id"]:
            raise PluginConflict(f"{name!r} was not installed from a market")
        await self.sync_market(row["market_id"])
        _, entry = await self._entry(f"{row['market_id']}:{name}")
        if entry.get("error"):
            raise MarketError(f"{name}: {entry['error']}")
        if entry["commit"] != row["source_commit"]:
            await self._sign_ins.cancel(name)
            async with self._lock:
                row = self._require(name)
                target = self.plugins_dir / name
                if not target.is_dir():
                    raise PluginConflict(f"{name!r} has no installed directory to update")
                previous_found = self._found.get(name)
                previous_settings = dict(self._settings.get(name, {}))
                enabled = bool(row["enabled"])
                failure = ""
                imported = False
                at_target: Found | None = None

                with tempfile.TemporaryDirectory(
                    prefix=f".{name}.update-", dir=self.plugins_dir
                ) as tmp:
                    work = Path(tmp)
                    fresh = work / name
                    backup = work / "previous"
                    failed = work / "failed"
                    await market.fetch(entry["url"], entry["commit"], entry["subdir"], fresh)
                    candidates = [f for f in from_directory(work) if f.name == name]
                    new_found = candidates[0] if candidates else None
                    if new_found is None:
                        failure = f"{name}: the fetched directory is not a plugin"
                    elif new_found.problems:
                        failure = "; ".join(new_found.problems)
                    else:
                        moved_old = False
                        new_in_place = False
                        try:
                            # Load against the final path: module-origin checks
                            # and sys.path must match the restored/installed tree.
                            self._unload(name)
                            target.rename(backup)
                            moved_old = True
                            fresh.rename(target)
                            new_in_place = True
                            at_target = replace(new_found, root=target)
                            self._found[name] = at_target
                            self._settings[name] = resolve(at_target.manifest, previous_settings)
                            imported = bool(at_target.contributions)
                            # Validate even a disabled update, then unload the
                            # trial if the owner had disabled the old plugin.
                            row["enabled"] = True
                            self._apply(name)
                            if name not in self._loaded:
                                raise LoadError(self._load_errors.get(name, "plugin did not load"))
                            row["enabled"] = enabled
                            if not enabled:
                                self._unload(name)
                        except Exception as exc:  # noqa: BLE001 -- any failed update must restore files
                            failure = self._load_errors.get(name) or str(exc)
                            row["enabled"] = enabled
                            self._unload(name)
                            if new_in_place and target.exists():
                                target.rename(failed)
                            if moved_old and backup.exists() and not target.exists():
                                backup.rename(target)
                            if previous_found is not None:
                                self._found[name] = previous_found
                            self._settings[name] = previous_settings
                            self._apply(name)
                            if enabled and name not in self._loaded:
                                restore_problem = self._load_errors.get(
                                    name, "the previous version did not load"
                                )
                                failure = (
                                    f"{failure}; restoring the previous version failed: "
                                    f"{restore_problem}"
                                )
                            await self._sync_host_channels()

                if failure:
                    self._update_errors[name] = (failure, imported)
                    await self._notify()
                    return await self._describe(name, await self._market_updates())

                assert at_target is not None
                async with self.db.transaction() as conn:
                    await self._upsert(
                        conn,
                        at_target,
                        source="market",
                        url=entry["url"],
                        commit=entry["commit"],
                        subdir=entry["subdir"],
                        market=row["market_id"],
                    )
                    await self._refresh(conn)
                self._update_errors.pop(name, None)
                self._notes.pop(name, None)
                await self._sync_host_channels()
            await self._notify()
        return await self._describe(name, await self._market_updates())

    async def uninstall(self, name: str) -> None:
        """Remove a plugin directory, its install record, settings, secrets,
        what Bots may use of it and what it reported. An installed package
        cannot be uninstalled here."""
        await self._sign_ins.cancel(name)
        async with self._lock:
            row = self._require(name)
            if row["bundled"] and name in self._found:
                raise PluginConflict(
                    f"{name!r} is installed with Prakta itself; disable it instead"
                )
            self._unload(name)
            path = Path(row["install_path"]) if row["install_path"] else None
            if path is not None and path.resolve().parent == self.plugins_dir.resolve():
                shutil.rmtree(path, ignore_errors=True)
            async with self.db.transaction() as conn:
                await conn.execute("DELETE FROM prakta.plugin_installs WHERE name = %s", (name,))
                await conn.execute("DELETE FROM prakta.plugin_events WHERE plugin = %s", (name,))
                await self._refresh(conn)
            await self.grants.forget_plugin(name)
            accessor = self.auth.plugin_secrets(name)
            for key in await accessor.keys():
                await accessor.delete(key)
            self._found.pop(name, None)
            self._notes.pop(name, None)
            self._update_errors.pop(name, None)
            await self._sync_host_channels()
        await self._notify()
