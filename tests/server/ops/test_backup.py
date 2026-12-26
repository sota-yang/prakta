"""Backups: what one holds, where it goes, and which old ones are pruned."""

from __future__ import annotations

import json
import stat
import tarfile
from pathlib import Path

from prakta.db import Database
from prakta.ops import InstallOptions

from .conftest import Machine, commit


def seed(machine: Machine) -> None:
    data = machine.home / "data"
    (data / "agents" / "main").mkdir(parents=True)
    (data / "USER.md").write_text("about me")
    (data / "agents" / "main" / "SOUL.md").write_text("soul")
    (machine.home / "secrets.json").write_text('{"owner_token": "ptok_x"}')


def old_backups(root: Path, *names: str) -> list[Path]:
    paths = [root / name for name in names]
    for path in paths:
        path.mkdir(parents=True)
    return paths


async def test_backup_holds_dump_data_and_secrets(machine: Machine, db: Database) -> None:
    seed(machine)
    made = await machine.ops(db).backup()

    assert made.parent == machine.home / "backups"
    assert stat.S_IMODE(made.stat().st_mode) == 0o700
    assert (made / "database.dump").read_bytes().startswith(b"PGDMP")
    with tarfile.open(made / "data.tar.gz") as archive:
        names = set(archive.getnames())
    assert {"data/USER.md", "data/agents/main/SOUL.md"} <= names
    assert json.loads((made / "secrets.json").read_text()) == {"owner_token": "ptok_x"}
    # The dump and the archive hold credentials and every conversation too.
    assert {stat.S_IMODE(file.stat().st_mode) for file in made.iterdir()} == {0o600}
    manifest = json.loads((made / "manifest.json").read_text())
    assert manifest["database"] == db.dsn.rsplit("/", 1)[-1]
    assert not list(made.parent.glob("*.partial"))


async def test_backup_dir_setting(machine: Machine, db: Database, tmp_path: Path) -> None:
    seed(machine)
    ops = machine.ops(db)
    target = tmp_path / "elsewhere"
    assert await ops.backup_dir() == machine.home / "backups"
    assert await ops.set_backup_dir(str(target)) == target

    assert (await ops.backup()).parent == target


async def test_a_backup_dir_inside_the_data_dir_is_not_archived(
    machine: Machine, db: Database
) -> None:
    seed(machine)
    ops = machine.ops(db)
    await ops.set_backup_dir(str(machine.home / "data" / "backups"))
    old_backups(machine.home / "data" / "backups", "20260101T000000Z")

    made = await ops.backup(keep=5)
    with tarfile.open(made / "data.tar.gz") as archive:
        assert not any("backups" in name for name in archive.getnames())


async def test_rotation_keeps_the_newest(machine: Machine, db: Database) -> None:
    seed(machine)
    root = machine.home / "backups"
    oldest, older, old = old_backups(
        root, "20260101T000000Z", "20260102T000000Z", "20260103T000000Z-pre-upgrade"
    )
    unrelated = old_backups(root, "20250101T000000Z.partial", "notes")

    made = await machine.ops(db).backup(keep=2)

    assert sorted(path.name for path in root.iterdir()) == sorted(
        [old.name, made.name, *(path.name for path in unrelated)]
    )
    assert not oldest.exists() and not older.exists()


async def test_rotation_spares_the_dump_a_rollback_needs(machine: Machine, db: Database) -> None:
    seed(machine)
    ops = machine.ops(db)
    await ops.install(InstallOptions())
    commit(machine.checkout, "v2")
    await ops.upgrade()
    pending = json.loads((machine.home / "ops" / "upgrade.json").read_text())["backup"]
    old_backups(machine.home / "backups", "20000101T000000Z")

    made = await ops.backup(keep=1)

    assert sorted(path.name for path in (machine.home / "backups").iterdir()) == sorted(
        [Path(pending).name, made.name]
    )


async def test_dry_run_backup_writes_nothing(machine: Machine, db: Database) -> None:
    seed(machine)
    made = await machine.ops(db, dry_run=True).backup()

    assert not made.exists()
    assert not (machine.home / "backups").exists()
    assert machine.runner.actions[0] == f"create {made}.partial"
