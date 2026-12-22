"""Read-only health facts for ``prakta ops status`` and the settings page.

Every probe degrades to ``unknown``: status is diagnostics and must work when
the database, systemd or the daemon is unavailable.  No new state is stored;
machine details come from the existing row and backup health from completed
backup directories.
"""

from __future__ import annotations

import contextlib
import getpass
import json
import re
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

import prakta
from prakta.machines import status_row

from . import backup as backups
from . import units, versions
from .context import Context
from .runner import Result

_STATE = re.compile(r"^[a-z][a-z-]*$")
_STAMP = "%Y%m%dT%H%M%SZ"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def parse_stamp(value: Any) -> datetime | None:
    """Backup manifests and directory names use the compact UTC stamp."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    try:
        parsed = datetime.strptime(text, _STAMP)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_state(result: Result) -> str:
    """A single systemd/loginctl value, or ``unknown`` when the probe failed."""
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if len(lines) != 1 or not _STATE.fullmatch(lines[0]):
        return "unknown"
    return lines[0]


def _age(then: datetime | None, now: datetime) -> int | None:
    if then is None:
        return None
    return max(0, int((now - then).total_seconds()))


def backup_summary(root: Path, now: datetime, *, dir_known: bool = True) -> dict[str, Any]:
    """The newest completed backup and whether its required files are present.

    A backup directory is renamed into its final name only after the dump,
    archive and manifest are written, so the newest final directory normally
    records a successful run.  An incomplete one is reported as failed rather
    than silently treated as good.
    """
    unknown = {
        "dir": str(root),
        "dir_known": dir_known,
        "last_path": None,
        "last_at": None,
        "age_seconds": None,
        "status": "unknown",
        "last_success": None,
    }
    if not dir_known:
        return unknown
    try:
        found = backups.backups(root)
    except OSError:
        return unknown
    if not found:
        return {
            **unknown,
            "status": "none" if dir_known else "unknown",
        }
    latest = found[-1]
    manifest_ok = True
    try:
        manifest = backups.read_json(latest / backups.MANIFEST)
    except (OSError, json.JSONDecodeError):
        manifest = {}
        manifest_ok = False
    created = parse_stamp(manifest.get("created_at")) or parse_stamp(latest.name[:16])
    complete = manifest_ok and all(
        (latest / name).is_file() for name in (backups.MANIFEST, backups.DUMP, backups.DATA)
    )
    status = "success" if complete else "failed"
    return {
        "dir": str(root),
        "dir_known": dir_known,
        "last_path": str(latest),
        "last_at": _iso(created),
        "age_seconds": _age(created, now),
        "status": status,
        "last_success": complete,
    }


def machine_summary(
    row: Mapping[str, Any] | None,
    *,
    connected: bool | None,
    now: datetime,
    known: bool = True,
) -> dict[str, Any]:
    """The main daemon's protocol/version/heartbeat.

    ``connected`` is ``None`` for the CLI, which cannot see the API process's
    live sockets; it then reports ``unknown`` instead of inferring "online"
    from a recent heartbeat.
    """
    if not known:
        return {
            "id": None,
            "name": None,
            "status": "unknown",
            "connected": None,
            "protocol": None,
            "version": None,
            "last_heartbeat": None,
            "heartbeat_age_seconds": None,
        }
    if row is None:
        return {
            "id": None,
            "name": None,
            "status": "not_registered",
            "connected": None,
            "protocol": None,
            "version": None,
            "last_heartbeat": None,
            "heartbeat_age_seconds": None,
        }
    info = row.get("info") or {}
    protocol = info.get("protocol")
    if not isinstance(protocol, int) or isinstance(protocol, bool):
        protocol = None
    last_seen = row.get("last_seen")
    if not isinstance(last_seen, datetime):
        last_seen = None
    if connected is None:
        status = "unknown"
    else:
        status = "online" if connected else ("offline" if last_seen else "connecting")
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "status": status,
        "connected": connected,
        "protocol": protocol,
        "version": row.get("daemon_version") or None,
        "last_heartbeat": _iso(last_seen),
        "heartbeat_age_seconds": _age(last_seen, now),
    }


def _server_summary(current: versions.Version | None) -> dict[str, Any]:
    return {
        "version": prakta.__version__,
        "commit": current.ref if current and current.kind == "commit" else None,
        "kind": current.kind if current else "unknown",
    }


async def _backup_dir(
    conn: psycopg.AsyncConnection[Any] | None, fallback: Path
) -> tuple[Path, bool]:
    """Read the general setting; ``dir_known`` is false when the DB/table is unavailable."""
    if conn is None:
        return fallback, False
    try:
        cur = await conn.execute(
            "SELECT value FROM prakta.ops_state WHERE key = %s", ("backup_dir",)
        )
        row = await cur.fetchone()
    except psycopg.errors.UndefinedTable:
        # An unmigrated database still has the documented default backup dir.
        return fallback, True
    except psycopg.Error:
        return fallback, False
    value = row[0] if row else None
    if isinstance(value, str) and value:
        return Path(value).expanduser(), True
    return fallback, True


async def collect(
    ctx: Context,
    *,
    connected_machine_ids: Collection[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Probe everything independently; a failure never becomes ``connected``."""
    moment = now or datetime.now(UTC)
    runner = ctx.runner
    current: versions.Version | None = None
    try:
        current = await ctx.current_version()
    except Exception:  # noqa: BLE001 -- diagnostics must not fail the status command
        current = None

    database_status = "disconnected"
    conn: psycopg.AsyncConnection[Any] | None = None
    row: Mapping[str, Any] | None = None
    machine_known = False
    root = ctx.config.home / "backups"
    dir_known = False
    try:
        conn = await psycopg.AsyncConnection.connect(
            ctx.config.database_url, connect_timeout=3, autocommit=True
        )
        await conn.execute("SELECT 1")
        database_status = "connected"
        root, dir_known = await _backup_dir(conn, root)
        try:
            row = await status_row(conn)
            machine_known = True
        except psycopg.Error:
            machine_known = False
    except Exception:  # noqa: BLE001 -- invalid DSN, timeout, auth failure: not connected
        database_status = "disconnected"
    finally:
        if conn is not None:
            with contextlib.suppress(psycopg.Error):
                await conn.close()

    active = parse_state(await runner.probe([*ctx.systemctl, "is-active", units.SERVER_UNIT]))
    enabled = parse_state(await runner.probe([*ctx.systemctl, "is-enabled", units.SERVER_UNIT]))
    user = ctx.environ.get("USER") or ctx.environ.get("LOGNAME")
    if not user:
        try:
            user = getpass.getuser()
        except Exception:  # noqa: BLE001 -- no usable account name
            user = ""
    linger = parse_state(
        await runner.probe(["loginctl", "show-user", user, "--property=Linger", "--value"])
        if user
        else Result(1, "", "")
    )

    connected: bool | None
    if connected_machine_ids is None or row is None:
        connected = None
    else:
        connected = str(row.get("id")) in connected_machine_ids
    return {
        "checked_at": _iso(moment),
        "server": _server_summary(current),
        "database": {"status": database_status},
        "service": {"unit": units.SERVER_UNIT, "active": active, "enabled": enabled},
        "linger": linger,
        "machine": machine_summary(row, connected=connected, now=moment, known=machine_known),
        "backup": backup_summary(root, moment, dir_known=dir_known),
    }


def format_status(status: Mapping[str, Any]) -> str:
    """The human-readable ``prakta ops status`` report."""
    server = status["server"]
    version = str(server["version"])
    if server.get("commit"):
        version += f" ({str(server['commit'])[:12]})"
    db = status["database"]["status"]
    service = status["service"]
    lines = [
        f"server: {version}",
        f"database: {db}",
        f"{service['unit']}: active={service['active']} enabled={service['enabled']}",
        f"linger: {status['linger']}",
    ]
    machine = status["machine"]
    if machine.get("id"):
        heartbeat = machine.get("last_heartbeat") or "never"
        lines.append(
            "machine "
            f"{machine['id']}: status={machine['status']} "
            f"protocol={machine.get('protocol') or 'unknown'} "
            f"version={machine.get('version') or 'unknown'} "
            f"last_heartbeat={heartbeat}"
        )
    else:
        lines.append(f"machine: {machine['status']}")
    backup = status["backup"]
    if backup["status"] == "none":
        lines.append(f"backup: none in {backup['dir']}")
    elif backup["last_at"]:
        age = backup.get("age_seconds")
        age_text = f", age={age}s" if age is not None else ""
        lines.append(
            f"backup: {backup['status']} at {backup['last_at']}{age_text} in {backup['dir']}"
        )
    else:
        lines.append(f"backup: {backup['status']} in {backup['dir']}")
    return "\n".join(lines)
