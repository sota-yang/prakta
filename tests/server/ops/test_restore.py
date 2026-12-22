"""Restore confirmation, archive containment and the service sequence."""

from __future__ import annotations

import io
import json
import os
import stat
import tarfile
from pathlib import Path

import pytest

from prakta.db import Database
from prakta.ops import OpsError, resolve_source, validate_archive

from .conftest import Machine


def make_backup(root: Path, *, data_name: str = "data") -> Path:
    source = root / "20261220T120000Z"
    source.mkdir(parents=True)
    (source / "database.dump").write_bytes(b"PGDMP fake")
    (source / "secrets.json").write_text('{"owner_token": "restored"}')
    (source / "manifest.json").write_text(
        json.dumps({"created_at": "20261220T120000Z", "version": "abc123"})
    )
    with tarfile.open(source / "data.tar.gz", "w:gz") as archive:
        for name, text in (
            (f"{data_name}/USER.md", "restored data"),
            (f"{data_name}/agents/main/SOUL.md", "soul"),
        ):
            info = tarfile.TarInfo(name)
            payload = text.encode()
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return source


def install_record(machine: Machine) -> None:
    machine.home.mkdir(parents=True, exist_ok=True)
    (machine.home / "ops").mkdir(exist_ok=True)
    (machine.home / "ops" / "install.json").write_text(
        json.dumps({"container": "prakta-postgres", "host": "127.0.0.1", "port": 7820})
    )


def escaping_archive(path: Path, name: str, *, link: bool = False) -> None:
    with tarfile.open(path, "w:gz") as archive:
        if link:
            info = tarfile.TarInfo("data/link")
            info.type = tarfile.SYMTYPE
            info.linkname = "../../outside"
            archive.addfile(info)
        else:
            info = tarfile.TarInfo(name)
            payload = b"x"
            info.size = 1
            archive.addfile(info, io.BytesIO(payload))


def test_resolve_accepts_a_directory_and_manifest(machine: Machine) -> None:
    source = make_backup(machine.root / "backups")

    assert resolve_source(source) == source
    assert resolve_source(source / "manifest.json") == source
    with pytest.raises(OpsError, match="not a backup manifest"):
        resolve_source(source / "database.dump")


def test_incomplete_backup_is_rejected(machine: Machine) -> None:
    source = machine.root / "backups" / "20261220T120000Z"
    source.mkdir(parents=True)
    (source / "database.dump").write_bytes(b"x")

    with pytest.raises(OpsError, match=r"missing data\.tar\.gz"):
        resolve_source(source)


@pytest.mark.parametrize(
    "name",
    ["../escape", "/etc/passwd", "data/../../escape", "other/USER.md", "data\\..\\escape"],
)
def test_archive_rejects_paths_outside_the_data_dir(tmp_path: Path, name: str) -> None:
    archive = tmp_path / "bad.tar.gz"
    escaping_archive(archive, name)

    with pytest.raises(OpsError, match=r"unsafe path|must contain only"):
        validate_archive(archive, tmp_path / "data")


def test_archive_rejects_links(tmp_path: Path) -> None:
    archive = tmp_path / "link.tar.gz"
    escaping_archive(archive, "data/link", link=True)

    with pytest.raises(OpsError, match="unsupported entry"):
        validate_archive(archive, tmp_path / "data")


async def test_restore_without_yes_only_prints_the_plan(machine: Machine) -> None:
    source = make_backup(machine.root / "backups")
    ops = machine.ops()

    with pytest.raises(OpsError, match="--yes"):
        await ops.restore(source, yes=False)

    assert machine.runner.calls == []
    output = machine.runner.text()
    assert "stop prakta.service" in output
    assert "prakta-machine.service" in output
    assert "Writes made after this backup" in output


async def test_dry_run_prints_but_changes_nothing(machine: Machine) -> None:
    source = make_backup(machine.root / "backups")
    install_record(machine)
    data = machine.home / "data"
    data.mkdir(parents=True)
    (data / "CURRENT").write_text("keep")
    secrets = machine.home / "secrets.json"
    secrets.write_text("current")
    ops = machine.ops(dry_run=True)

    await ops.restore(source, yes=False)

    assert (data / "CURRENT").read_text() == "keep"
    assert secrets.read_text() == "current"
    output = machine.runner.text()
    assert "systemctl --user stop prakta.service" in output
    assert "systemctl --user start prakta.service" in output
    assert "stop prakta-machine.service" not in output


async def test_confirmed_restore_replaces_data_and_private_secrets(machine: Machine) -> None:
    source = make_backup(machine.root / "backups")
    install_record(machine)
    data = machine.home / "data"
    data.mkdir(parents=True)
    (data / "CURRENT").write_text("old")
    secrets = machine.home / "secrets.json"
    secrets.write_text("old")
    secrets.chmod(0o644)
    ops = machine.ops()

    restored = await ops.restore(source / "manifest.json", yes=True)

    assert restored == source
    assert (data / "USER.md").read_text() == "restored data"
    assert (data / "agents" / "main" / "SOUL.md").read_text() == "soul"
    assert not (data / "CURRENT").exists()
    assert json.loads(secrets.read_text()) == {"owner_token": "restored"}
    assert stat.S_IMODE(secrets.stat().st_mode) == 0o600
    assert machine.runner.ran("systemctl", "--user", "stop", "prakta.service")
    assert machine.runner.ran("systemctl", "--user", "start", "prakta.service")
    assert not machine.runner.ran("systemctl", "--user", "stop", "prakta-machine.service")
    assert not list(machine.home.glob(".data.restore-*"))
    assert not list(machine.home.glob(".data.old-*"))


async def test_restore_keeps_the_backups_inside_the_data_dir(machine: Machine) -> None:
    data = machine.home / "data"
    source = make_backup(data / "backups")
    (data / "backups" / "20261221T000000Z").mkdir()
    install_record(machine)

    await machine.ops().restore(source, yes=True)

    assert (data / "USER.md").read_text() == "restored data"
    assert (source / "database.dump").read_bytes() == b"PGDMP fake"
    assert (data / "backups" / "20261221T000000Z").is_dir()
    assert not list(machine.home.glob(".data.old-*"))


async def test_unsafe_archive_is_rejected_before_stopping_the_service(machine: Machine) -> None:
    source = make_backup(machine.root / "backups")
    escaping_archive(source / "data.tar.gz", "../escape")
    ops = machine.ops()

    with pytest.raises(OpsError):
        await ops.restore(source, yes=True)

    assert machine.runner.calls == []


async def test_a_backup_of_a_data_dir_with_links_restores(
    machine: Machine, db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    data = machine.home / "data"
    plugin = data / "plugins" / "market"
    plugin.mkdir(parents=True)
    (data / "USER.md").write_text("about me")
    (plugin / "README.md").write_text("readme")
    (plugin / "LINK.md").symlink_to("README.md")
    (plugin / "outside").symlink_to(machine.root)
    os.link(plugin / "README.md", plugin / "README-copy.md")
    os.mkfifo(data / "pipe")
    install_record(machine)
    ops = machine.ops(db)

    with caplog.at_level("WARNING", logger="prakta.ops"):
        made = await ops.backup()
    validate_archive(made / "data.tar.gz", data)
    left_out = {Path(str(r.args[0])).name for r in caplog.records if isinstance(r.args, tuple)}
    assert left_out == {"LINK.md", "outside", "pipe"}

    (data / "USER.md").write_text("changed after the backup")
    await ops.restore(made, yes=True)

    assert (data / "USER.md").read_text() == "about me"
    assert (plugin / "README.md").read_text() == "readme"
    assert (plugin / "README-copy.md").read_text() == "readme"
    assert not (plugin / "LINK.md").exists() and not (plugin / "outside").is_symlink()
    assert not (data / "pipe").exists()
