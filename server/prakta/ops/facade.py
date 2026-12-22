"""The ``ops`` block: install, upgrade, rollback and backup of Prakta on its
machine, and the settings that govern them (Decisions 12, 15)."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import errors
from psycopg.types.json import Jsonb

from prakta import Facade
from prakta.auth import Auth
from prakta.config import Config
from prakta.db import Database

from . import backup as backups
from . import install as installing
from . import postgres, units
from . import restore as restoring
from . import status as health
from . import upgrade as upgrading
from .backup import read_json
from .context import Context, HealthCheck, http_health
from .runner import Clock, OpsError, Runner, SystemClock
from .versions import Source, Version, detect_source

BACKUP_DIR = "backup_dir"
SELF_UPGRADE = "self_upgrade_enabled"
ROLLBACK_VERIFIED = "rollback_verified"


class RollbackNotVerified(OpsError):
    """Self-upgrade stays off until ``prakta ops verify-rollback`` succeeded here."""


class SelfUpgradeDisabled(OpsError):
    """Prakta may not upgrade itself: the owner has not switched it on."""


class Ops(Facade):
    """Operating Prakta on its machine.

    Invariants:

    * Upgrading restarts ``prakta.service`` only; the daemon and its runs
      keep going. Before an upgrade the database, data dir and secrets file
      are backed up and the running version is recorded; a version that
      fails ``/api/health`` within the timeout is replaced by the previous
      one and the pre-upgrade database is restored.
    * ``self_upgrade_enabled`` can be switched on only after
      :meth:`verify_rollback` has succeeded on this machine (Decision 15).
    * The database URL lives in the secrets file, never in a unit's
      environment (agent shells inherit the server's environment).
    * Every machine change goes through the :class:`Runner`; a dry-run
      runner prints the change instead.
    """

    dependencies = (Database, Auth)

    def __init__(
        self,
        db: Database,
        auth: Auth,
        *,
        config: Config | None = None,
        runner: Runner | None = None,
        clock: Clock | None = None,
        source: Source | None = None,
        environ: Mapping[str, str] | None = None,
        health: HealthCheck | None = None,
    ) -> None:
        self.db = db
        self.auth = auth
        self._config = config
        self._runner = runner
        self._clock = clock
        self._source = source
        self._environ = environ
        self._health = health
        #: Cached self-upgrade switch so the agent tool extension can decide
        #: synchronously whether to offer the tool; refreshed by load/set.
        self.self_upgrade_on = False

    async def load_settings(self) -> None:
        """Read the switch at server start (the table may be absent pre-migration)."""
        self.self_upgrade_on = await self.self_upgrade_enabled()

    def _context(self) -> Context:
        environ = os.environ if self._environ is None else self._environ
        config = dataclasses.replace(self._config or Config.from_env(), database_url=self.db.dsn)
        return Context(
            config=config,
            runner=self._runner or Runner(),
            clock=self._clock or SystemClock(),
            source=self._source or detect_source(),
            environ=environ,
            units_dir=units.units_dir(environ),
            health=self._health or http_health,
        )

    # -- settings --------------------------------------------------------

    async def _get(self, key: str) -> Any:
        # The CLI never migrates (a dump taken before an upgrade must keep the
        # old schema), so the table may not exist before the first start.
        try:
            async with self.db.transaction() as conn:
                cursor = await conn.execute(
                    "SELECT value FROM prakta.ops_state WHERE key = %s", (key,)
                )
                row = await cursor.fetchone()
        except errors.UndefinedTable:
            return None
        return row[0] if row else None

    async def _set(self, key: str, value: Any) -> None:
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.ops_state (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                (key, Jsonb(value)),
            )

    async def backup_dir(self) -> Path:
        """Where backups go (general settings ``backup_dir``; default ``<home>/backups``)."""
        value = await self._get(BACKUP_DIR)
        if isinstance(value, str) and value:
            return Path(value).expanduser()
        return (self._config or Config.from_env()).home / "backups"

    async def set_backup_dir(self, path: str) -> Path:
        if not path.strip():
            raise ValueError("the backup directory must not be empty")
        await self._set(BACKUP_DIR, path.strip())
        return await self.backup_dir()

    async def self_upgrade_enabled(self) -> bool:
        """Whether Prakta may merge and upgrade itself without asking."""
        return await self._get(SELF_UPGRADE) is True

    async def set_self_upgrade_enabled(self, enabled: bool) -> None:
        """Raises :class:`RollbackNotVerified` when switching on before a verified rollback."""
        if enabled and await self.rollback_verified() is None:
            raise RollbackNotVerified(
                "rollback has not been verified on this machine; "
                "run `prakta ops verify-rollback` first"
            )
        await self._set(SELF_UPGRADE, enabled)
        self.self_upgrade_on = enabled

    async def rollback_verified(self) -> dict[str, str] | None:
        """``{"version", "at"}`` of the last successful rollback rehearsal, or ``None``."""
        value = await self._get(ROLLBACK_VERIFIED)
        return value if isinstance(value, dict) else None

    async def request_self_upgrade(self, target: str | None = None) -> None:
        """Start ``prakta upgrade`` in its own transient unit, so restarting
        ``prakta.service`` does not stop it. Raises :class:`SelfUpgradeDisabled`."""
        if not await self.self_upgrade_enabled():
            raise SelfUpgradeDisabled("self-upgrade is off; the owner upgrades by hand")
        ctx = self._context()
        argv = [
            "systemd-run", "--user", "--collect", "--unit", "prakta-upgrade",
            f"--property=EnvironmentFile={ctx.env_path}",
            str(ctx.source.prakta), "upgrade",
        ]  # fmt: skip
        await ctx.runner.run([*argv, "--to", target] if target else argv)

    # -- machine operations ----------------------------------------------

    async def install(self, options: installing.InstallOptions) -> None:
        """Set this machine up (idempotent); see :mod:`prakta.ops.install`."""
        await installing.run(self._context(), options, self.auth.initialize)

    async def backup(self, *, keep: int = backups.DEFAULT_KEEP, label: str = "") -> Path:
        """Back up the database, data dir and secrets file; keep the newest ``keep``."""
        return await self._backup(self._context(), keep=keep, label=label)

    async def restore(
        self, source: Path, *, yes: bool, timeout: float = restoring.DEFAULT_TIMEOUT
    ) -> Path:
        """Restore a backup; without ``yes`` print the plan and refuse."""
        return await restoring.restore(self._context(), source, yes=yes, timeout=timeout)

    async def status(self, *, connected_machine_ids: set[str] | None = None) -> dict[str, Any]:
        """Read-only server/database/unit/daemon/backup health; unknown stays unknown."""
        return await health.collect(self._context(), connected_machine_ids=connected_machine_ids)

    async def _backup(self, ctx: Context, *, keep: int, label: str) -> Path:
        url = ctx.config.database_url
        container = read_json(ctx.install_record).get("container")
        pending = read_json(ctx.upgrade_record)
        needed = pending.get("backup") and pending.get("status") != upgrading.ROLLED_BACK
        protect = [Path(pending["backup"])] if needed else []
        good = Version.from_json(read_json(ctx.install_record).get("good"))
        return await backups.run(
            ctx.runner,
            root=await self.backup_dir(),
            url=url,
            tools=await postgres.tools(url, container),
            data_dir=ctx.config.data_dir,
            secrets=ctx.config.secrets_path,
            version=good.label if good else "",
            label=label,
            keep=keep,
            protect=protect,
        )

    async def upgrade(
        self, target: str | None = None, *, timeout: float = upgrading.DEFAULT_TIMEOUT
    ) -> Version:
        """Upgrade the server to ``target``; rolls back and raises when unhealthy."""
        ctx = self._context()
        return await upgrading.upgrade(
            ctx,
            target,
            backup=lambda: self._backup(ctx, keep=backups.DEFAULT_KEEP, label="pre-upgrade"),
            timeout=timeout,
        )

    async def upgrade_daemon(self) -> None:
        """Reinstall and restart this machine's daemon; its runs survive."""
        await upgrading.upgrade_daemon(self._context())

    async def rollback(self, *, timeout: float = upgrading.DEFAULT_TIMEOUT) -> Version:
        """Restore the version and database from before the last upgrade."""
        return await upgrading.rollback(self._context(), timeout=timeout)

    async def verify_rollback(self, *, timeout: float = upgrading.DEFAULT_TIMEOUT) -> Version:
        """Rehearse upgrade + rollback to the running version and record success."""
        ctx = self._context()
        version = await upgrading.verify_rollback(
            ctx,
            backup=lambda: self._backup(ctx, keep=backups.DEFAULT_KEEP, label="rehearsal"),
            timeout=timeout,
        )
        if not ctx.runner.dry_run:
            # The rehearsal restored the database, so this is written afterwards.
            at = datetime.now(UTC).isoformat()
            await self._set(ROLLBACK_VERIFIED, {"version": version.label, "at": at})
        return version
