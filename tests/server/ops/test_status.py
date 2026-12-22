"""Status projections: ages, unknown probes and readable output."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from prakta.ops import (
    Result,
    backup_summary,
    format_status,
    machine_summary,
    parse_stamp,
    parse_state,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def completed(root: Path, name: str = "20261220T110000Z", *, complete: bool = True) -> Path:
    path = root / name
    path.mkdir(parents=True)
    (path / "manifest.json").write_text(json.dumps({"created_at": name}))
    if complete:
        (path / "database.dump").write_bytes(b"dump")
        (path / "data.tar.gz").write_bytes(b"data")
    return path


def test_parse_stamp_accepts_compact_and_iso() -> None:
    assert parse_stamp("20261220T110000Z") == datetime(2026, 12, 20, 11, tzinfo=UTC)
    assert parse_stamp("2026-12-20T11:00:00+00:00") == parse_stamp("20261220T110000Z")
    assert parse_stamp("not-a-time") is None


def test_systemd_state_must_be_a_single_known_token() -> None:
    assert parse_state(Result(0, "active\n")) == "active"
    assert parse_state(Result(0, "enabled\n")) == "enabled"
    assert parse_state(Result(1, "", "no such unit")) == "unknown"
    assert parse_state(Result(0, "active\nfailed\n")) == "unknown"


def test_latest_backup_age_and_success(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    completed(root, "20261220T100000Z")
    latest = completed(root, "20261220T115900Z")

    summary = backup_summary(root, NOW)

    assert summary["last_path"] == str(latest)
    assert summary["last_at"] == "2026-12-20T11:59:00+00:00"
    assert summary["age_seconds"] == 60
    assert summary["status"] == "success"
    assert summary["last_success"] is True


def test_incomplete_latest_backup_is_failed_not_successful(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    completed(root, "20261220T100000Z")
    completed(root, "20261220T115900Z", complete=False)

    summary = backup_summary(root, NOW)

    assert summary["status"] == "failed"
    assert summary["last_success"] is False
    assert summary["age_seconds"] == 60


def test_no_backups_and_unknown_directory_setting(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    assert backup_summary(root, NOW)["status"] == "none"

    unknown = backup_summary(root, NOW, dir_known=False)
    assert unknown["status"] == "unknown"
    assert unknown["last_success"] is None


def test_machine_keeps_protocol_and_heartbeat_when_live_state_is_unknown() -> None:
    row = {
        "id": "main",
        "name": "开发机",
        "daemon_version": "1.2.3",
        "last_seen": datetime(2026, 12, 20, 11, 59, 30, tzinfo=UTC),
        "info": {"protocol": 1},
    }

    summary = machine_summary(row, connected=None, now=NOW)

    assert summary["status"] == "unknown"
    assert summary["connected"] is None
    assert summary["protocol"] == 1
    assert summary["version"] == "1.2.3"
    assert summary["heartbeat_age_seconds"] == 30

    online = machine_summary(row, connected=True, now=NOW)
    assert online["status"] == "online"
    offline = machine_summary(row, connected=False, now=NOW)
    assert offline["status"] == "offline"


def test_unreadable_machine_row_is_unknown_not_unregistered() -> None:
    summary = machine_summary(None, connected=None, now=NOW, known=False)
    assert summary["status"] == "unknown"
    assert summary["id"] is None


def test_text_status_names_unknown_instead_of_claiming_health(tmp_path: Path) -> None:
    status = {
        "checked_at": "2026-12-20T12:00:00+00:00",
        "server": {"version": "2.0.0", "commit": None, "kind": "package"},
        "database": {"status": "disconnected"},
        "service": {"unit": "prakta.service", "active": "unknown", "enabled": "unknown"},
        "linger": "unknown",
        "machine": machine_summary(None, connected=None, now=NOW),
        "backup": backup_summary(tmp_path / "backups", NOW),
    }

    text = format_status(status)

    assert "server: 2.0.0" in text
    assert "database: disconnected" in text
    assert "active=unknown enabled=unknown" in text
    assert "linger: unknown" in text
    assert "machine: not_registered" in text
    assert "backup: none" in text
