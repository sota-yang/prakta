"""Upgrade the server, and roll back to the previous version and the
pre-upgrade database when the new one fails its health check.

Only ``prakta.service`` is restarted: the daemon keeps running, and so do
the workers it supervises.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import postgres, units, versions
from .backup import DUMP, read_json, write_json
from .context import Context
from .runner import OpsError
from .versions import Version

DEFAULT_TIMEOUT = 60.0

UPGRADING = "upgrading"
DONE = "done"
ROLLING_BACK = "rolling_back"
ROLLED_BACK = "rolled_back"
ROLLBACK_FAILED = "rollback_failed"

Backup = Callable[[], Awaitable[Path]]


def server_url(ctx: Context) -> str:
    record = read_json(ctx.install_record)
    host = str(record.get("host") or "127.0.0.1")
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"http://{host}:{int(record.get('port') or 7820)}"


async def _good(ctx: Context) -> Version:
    """The last version that passed its health check, else what is on disk now."""
    recorded = Version.from_json(read_json(ctx.install_record).get("good"))
    return recorded or await ctx.current_version()


async def _target(ctx: Context, ref: str | None) -> Version | None:
    """The version ``ref`` names; ``None`` for "the newest package" (known after installing)."""
    checkout = ctx.source.checkout
    if checkout is None:
        return Version("package", ref) if ref else None
    try:
        return Version("commit", await versions.resolve_commit(ctx.runner, checkout, ref or "HEAD"))
    except OpsError:
        if ref is None:
            raise
    await ctx.runner.run(["git", "-C", str(checkout), "fetch", "--quiet", "--all"])
    return Version("commit", await versions.resolve_commit(ctx.runner, checkout, ref))


def _update(ctx: Context, path: Path, values: dict[str, Any]) -> None:
    if not ctx.runner.dry_run:
        write_json(path, {**read_json(path), **values})


async def upgrade(
    ctx: Context,
    ref: str | None,
    *,
    backup: Backup,
    timeout: float = DEFAULT_TIMEOUT,
    rehearsal: bool = False,
) -> Version:
    """Upgrade to ``ref`` (default: the checkout's HEAD, or the newest package).

    Raises :class:`OpsError` after rolling back when the new version does
    not pass its health check within ``timeout`` seconds.
    """
    runner = ctx.runner
    previous = await _good(ctx)
    if ctx.source.checkout is not None:
        await versions.ensure_clean(runner, ctx.source.checkout)
    target = await _target(ctx, ref)
    if target == previous and not rehearsal:
        runner.say(f"already at {previous.label}; nothing to upgrade")
        return previous

    saved = await backup()
    _update(
        ctx,
        ctx.upgrade_record,
        {
            "status": UPGRADING,
            "previous": previous.to_json(),
            "target": target.to_json() if target else None,
            "backup": str(saved),
            "started_at": datetime.now(UTC).isoformat(),
            "error": "",
        },
    )
    error = ""
    installed: Version | None = None
    try:
        installed = await _install(ctx, target)
        await runner.run([*ctx.systemctl, "restart", units.SERVER_UNIT])
        healthy = runner.dry_run or await ctx.wait_healthy(server_url(ctx), timeout)
        if not healthy:
            error = f"no answer from {server_url(ctx)}/api/health within {timeout:.0f}s"
    except OpsError as exc:
        error = str(exc)

    if installed is not None and not error:
        _update(ctx, ctx.upgrade_record, {"status": DONE, "target": installed.to_json()})
        _update(ctx, ctx.install_record, {"good": installed.to_json()})
        runner.say(f"upgraded {previous.label} -> {installed.label}")
        return installed

    runner.say(f"upgrade failed: {error}; rolling back to {previous.label}")
    _update(ctx, ctx.upgrade_record, {"error": error})
    await rollback(ctx, timeout=timeout)
    raise OpsError(f"upgrade failed ({error}); rolled back to {previous.label}")


async def _install(ctx: Context, target: Version | None) -> Version:
    if target is not None:
        await versions.install(ctx.runner, ctx.source, target)
        return target
    python = str(ctx.source.python)
    await ctx.runner.run(["uv", "pip", "install", "--python", python, "--upgrade", "prakta"])
    return await versions.installed_package_version(ctx.runner, ctx.source)


async def rollback(ctx: Context, *, timeout: float = DEFAULT_TIMEOUT) -> Version:
    """Put back the version and database from before the last upgrade."""
    runner = ctx.runner
    record = read_json(ctx.upgrade_record)
    previous = Version.from_json(record.get("previous"))
    pending = (UPGRADING, DONE, ROLLING_BACK, ROLLBACK_FAILED)
    if previous is None or record.get("status") not in pending:
        raise OpsError("nothing to roll back: no upgrade is recorded since the last rollback")
    dump = Path(str(record.get("backup"))) / DUMP
    if not runner.dry_run and not dump.is_file():
        raise OpsError(f"the pre-upgrade dump {dump} is missing; restore by hand from a backup")

    _update(ctx, ctx.upgrade_record, {"status": ROLLING_BACK})
    url = ctx.config.database_url
    container = read_json(ctx.install_record).get("container")
    try:
        # Reinstalled first: if that fails the database is still untouched.
        await versions.install(runner, ctx.source, previous)
        await runner.run([*ctx.systemctl, "stop", units.SERVER_UNIT])
        await postgres.restore(runner, await postgres.tools(url, container), url, dump)
        await runner.run([*ctx.systemctl, "start", units.SERVER_UNIT])
        if not runner.dry_run and not await ctx.wait_healthy(server_url(ctx), timeout):
            raise OpsError(f"{previous.label} does not answer either")
    except OpsError as exc:
        _update(ctx, ctx.upgrade_record, {"status": ROLLBACK_FAILED})
        raise OpsError(
            f"rollback to {previous.label} failed: {exc}. The pre-upgrade backup is "
            f"{dump.parent}; see `journalctl --user -u prakta`"
        ) from exc
    _update(ctx, ctx.upgrade_record, {"status": ROLLED_BACK})
    _update(ctx, ctx.install_record, {"good": previous.to_json()})
    runner.say(f"rolled back to {previous.label}")
    return previous


async def verify_rollback(
    ctx: Context, *, backup: Backup, timeout: float = DEFAULT_TIMEOUT
) -> Version:
    """Rehearse on this machine: upgrade to the same version, check health, roll back.

    Writes made between the rehearsal's backup and its restore are lost.
    """
    current = await _good(ctx)
    await upgrade(ctx, current.ref, backup=backup, timeout=timeout, rehearsal=True)
    return await rollback(ctx, timeout=timeout)


async def upgrade_daemon(ctx: Context) -> None:
    """Reinstall the daemon from this Prakta's source and restart it.

    Its unit has ``KillMode=process``: runs live under their own
    supervisors and outlive the restart.
    """
    await ctx.install_daemon()
    await ctx.runner.run([*ctx.systemctl, "restart", units.MACHINE_UNIT])
