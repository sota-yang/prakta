"""The ``plugins`` block: discovery, manifests, settings/secrets, kinds, market.

Implements Decisions 25-29. Plugins come from entry points of installed
packages (groups ``prakta.workers|cards|panels|jobs`` plus noeta's own
``noeta.channels`` and ``noeta.plugins``) and from plugin directories under
``<data dir>/plugins/<name>/`` whose manifest ``brings`` lists ``module:attr``
per kind. Third-party code is not isolated: it runs in the server process with
the owner's file, secret and network reach. MCP declarations default to
``audience: owner`` and are filtered by conversation before noeta resolves
their credentials. Installed metadata and typed settings live in Postgres;
secrets live in the owner secrets file. Market entries are pinned to commits
in a git marketplace repo; install copies code and runs nothing.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import prakta_sdk
from prakta import Facade, config
from prakta.auth import Auth
from prakta.db import Database
from prakta.noeta_host import NoetaHost

from . import manifest as mf
from . import market
from .discovery import EntryPointSource, Found, discover, from_directory
from .loading import Loaded, LoadError, Made, as_noeta_channel, load, unload
from .market import MarketError
from .settings import missing, resolve, split

log = logging.getLogger("prakta.plugins")

#: How long one card or panel may take to produce its data.
DATA_TIMEOUT = 30.0

_SHAPES = (
    prakta_sdk.Rows,
    prakta_sdk.Number,
    prakta_sdk.Markdown,
    prakta_sdk.Diff,
    prakta_sdk.FileTree,
    prakta_sdk.Url,
)


class PluginConflict(Exception):
    """The request clashes with the plugin's state (HTTP 409)."""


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


async def _rows(conn: AsyncConnection[Any], sql: str, params: Any = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql), params)
    return await cursor.fetchall()


def _installed_entry_points(group: str) -> Iterable[EntryPoint]:
    return entry_points(group=group)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _integer(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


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
    * Disabling a plugin removes its cards/panels/jobs/workers from the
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
        self._machine: Callable[[], prakta_sdk.Machine | None] = lambda: None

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
        await self.sync_installs()
        for name, loaded in sorted(self._loaded.items()):
            for factory in loaded.get("extensions").values():
                self.noeta_host.register_extension(factory)
            if loaded.get("extensions"):
                self._host_extensions.add(name)
        await self._sync_host_channels()

    async def _sync_host_channels(self) -> None:
        """Run exactly the active plugins' channels under the noeta host: a
        channel whose plugin was disabled (or reloaded, making a new one)
        stops, a new one starts."""
        active: dict[str, set[Any]] = {}
        for plugin, _item, channel in self._active("channels").values():
            active.setdefault(plugin, set()).add(channel)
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

    def set_machine_provider(self, provider: Callable[[], prakta_sdk.Machine | None]) -> None:
        """Where :meth:`context` finds the main machine when its caller
        names none (the composition root hands in the machines block's)."""
        self._machine = provider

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
                await self._refresh(conn)
            self._found = {f.name: f for f in found}
            for name in {*self._found, *self._loaded}:
                self._apply(name)
        return await self.list_installed()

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
                # Only the first install takes the default; later the owner's choice stands.
                "enabled": manifest.get("enabled_by_default", True) is not False,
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
        channel_name = (brings.get("channels") or [None])[0]
        health_fn = getattr(self.noeta_host, "channel_health", None)
        raw_health = health_fn(str(channel_name)) if channel_name and callable(health_fn) else []
        health: list[dict[str, Any]] = raw_health if isinstance(raw_health, list) else []
        stopped = next(
            (h for h in health if isinstance(h, dict) and not h.get("running")),
            None,
        )
        sub = ""
        if stopped is not None and stopped.get("last_error"):
            sub = f"渠道已停止，稍后自动重启：{stopped['last_error']}"  # noqa: RUF001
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
            "channel": (brings.get("channels") or [None])[0],
            "overview_card_id": (brings.get("cards") or [None])[0],
            "has_settings": bool(mf.setting_fields(manifest) or mf.secret_fields(manifest)),
            "needs_configuration": bool(lacking),
            "missing": lacking,
            "brings": brings,
            "sections": sections,
            **mf.page_copy(manifest, name),
            "path": row["install_path"],
        }

    async def enable(self, name: str) -> dict[str, Any]:
        """Enable a plugin and register its contributions."""
        return await self._set_enabled(name, True)

    async def disable(self, name: str) -> dict[str, Any]:
        """Disable a plugin and deregister its contributions."""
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

    async def reload(self, name: str) -> None:
        """Make the plugin's contributions afresh (a plugin directory's
        modules are imported again)."""
        async with self._lock:
            self._require(name)
            self._unload(name)
            self._apply(name)
            await self._sync_host_channels()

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
        async with self.db.transaction() as conn:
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
    ) -> prakta_sdk.PluginContext:
        """The :class:`prakta_sdk.PluginContext` for a plugin: its resolved
        settings, its secrets (``auth.plugin_secrets``), its data dir, the
        shared skills directories, ``machine`` (default: the main machine
        when connected) and ``messenger`` (a scheduled job's run only)."""
        self._require(name)
        data_dir = self.plugin_data_dir(name)
        data_dir.mkdir(parents=True, exist_ok=True)
        return prakta_sdk.PluginContext(
            name=name,
            settings=dict(self._settings.get(name, {})),
            secrets=self.auth.plugin_secrets(name),
            data_dir=str(data_dir),
            log=logging.getLogger(f"prakta.plugin.{name}"),
            machine=machine or self._machine(),
            messenger=messenger,
            skills=self.skill_dirs,
        )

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
        the plugin's secret namespace. The internal ``audience`` marker is
        consumed by the noeta host, never passed to noeta or the model;
        undeclared audiences fail closed as owner-only."""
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

    def _descriptor(self, key: str, plugin: str, item: str, obj: Any) -> dict[str, Any]:
        icon = getattr(obj, "icon", "") or self._manifest(plugin).get("icon") or ""
        return {
            "id": key,
            "title": getattr(obj, "title", "") or item,
            "icon": icon or None,
            "plugin_id": plugin,
        }

    async def _shape(self, plugin: str, what: str, run: Awaitable[Any]) -> Any:
        try:
            shape = await asyncio.wait_for(run, DATA_TIMEOUT)
            if not isinstance(shape, _SHAPES):
                raise TypeError(f"returned {type(shape).__name__}, not a prakta_sdk shape")
            return prakta_sdk.to_json(shape)
        except Exception as exc:  # noqa: BLE001 -- a failing plugin shows as an error shape
            message = await self._scrub(plugin, f"{type(exc).__name__}: {exc}")
            log.warning("plugin %s %s failed: %s", plugin, what, message)
            return prakta_sdk.to_json(prakta_sdk.Markdown(text=f"{what} failed: {message}"))

    async def cards(self) -> list[dict[str, Any]]:
        """``CardDescriptor`` of every active card."""
        return [
            {**self._descriptor(key, plugin, item, card), "kind": "plugin"}
            for key, (plugin, item, card) in self._active("cards").items()
        ]

    async def card_data(
        self, card_id: str, *, machine: prakta_sdk.Machine | None = None
    ) -> dict[str, Any]:
        """One ``Card``: its descriptor and its ``data(ctx)`` shape as JSON.
        A failing card yields a Markdown shape saying so."""
        plugin, item, card = self._active("cards")[card_id]
        data = await self._shape(
            plugin, f"card {item}", card.data(self.context(plugin, machine=machine))
        )
        return {
            "descriptor": {**self._descriptor(card_id, plugin, item, card), "kind": "plugin"},
            "data": data,
        }

    async def cards_data(
        self, *, machine: prakta_sdk.Machine | None = None
    ) -> list[dict[str, Any]]:
        """Every active card with its data (``listCards``)."""
        keys = list(self._active("cards"))
        return list(await asyncio.gather(*(self.card_data(k, machine=machine) for k in keys)))

    async def panels_for(self, target_kind: str) -> list[dict[str, Any]]:
        """Descriptors of the active panels applying to ``branch`` or ``agent``."""
        return [
            {**self._descriptor(key, plugin, item, panel), "applies_to": panel.applies_to}
            for key, (plugin, item, panel) in self._active("panels").items()
            if panel.applies_to == target_kind
        ]

    async def panel_data(self, panel_id: str, target: prakta_sdk.PanelTarget) -> dict[str, Any]:
        """``PanelData`` for one panel and target (the caller resolves the
        branch's machine, worktree path and base into ``target``)."""
        plugin, item, panel = self._active("panels")[panel_id]
        if panel.applies_to != target.kind:
            raise ValueError(f"panel {panel_id!r} is for a {panel.applies_to}, not a {target.kind}")
        data = await self._shape(plugin, f"panel {item}", panel.data(self.context(plugin), target))
        return {**self._descriptor(panel_id, plugin, item, panel), "data": data}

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
        """Active channel contributions (for routing's outbound sends)."""
        return [
            PluginChannel(plugin=plugin, name=item, channel=channel)
            for plugin, item, channel in self._active("channels").values()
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
            "installed": entry["name"] in self._rows,
            "error": entry.get("error") or None,
            **mf.page_copy(entry.get("manifest") or {}, entry["name"]),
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
            "card_added": bool(plugin["loaded"] and plugin["brings"].get("cards")),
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
            async with self._lock:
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
        """Remove a plugin directory, its install record, settings and
        secrets. An installed package cannot be uninstalled here."""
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
                await self._refresh(conn)
            accessor = self.auth.plugin_secrets(name)
            for key in await accessor.keys():
                await accessor.delete(key)
            self._found.pop(name, None)
            self._notes.pop(name, None)
            self._update_errors.pop(name, None)
            await self._sync_host_channels()
        await self._notify()
