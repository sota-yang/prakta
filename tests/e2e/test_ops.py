"""``prakta install --dry-run`` and ``prakta backup`` as real processes, against
the test Postgres, with every home-like path in a temporary directory."""

import os
import shutil
import stat
import subprocess
import tarfile
import time
from pathlib import Path

import pytest


def prakta() -> str:
    executable = shutil.which("prakta")
    assert executable, "the prakta console script is not installed"
    return executable


class Env(dict[str, str]):
    def __repr__(self) -> str:  # a failure report must not print the environment's secrets
        return f"Env(PRAKTA_HOME={self['PRAKTA_HOME']!r})"


@pytest.fixture
def env(tmp_path: Path, database_url: str) -> dict[str, str]:
    return Env(
        os.environ,
        HOME=str(tmp_path / "user"),
        XDG_CONFIG_HOME=str(tmp_path / "config"),
        PRAKTA_HOME=str(tmp_path / "prakta"),
        PRAKTA_DATABASE_URL=database_url,
    )


def made(done: subprocess.CompletedProcess[str]) -> Path:
    return Path(done.stdout.strip().splitlines()[-1].removeprefix("backup: "))


def run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [prakta(), *args], env=env, capture_output=True, text=True, timeout=180, check=False
    )


def test_install_dry_run_changes_nothing(env: dict[str, str], tmp_path: Path) -> None:
    done = run(env, "install", "--dry-run")

    assert done.returncode == 0, done.stderr
    units = tmp_path / "config" / "systemd" / "user"
    for line in (
        f"would write {units / 'prakta.service'}",
        f"would write {units / 'prakta-backup.timer'}",
        "would run systemctl --user enable prakta.service prakta-backup.timer",
        "local-join --server http://127.0.0.1:7820",
        "dry run: nothing changed",
    ):
        assert line in done.stdout
    assert sorted(path.name for path in tmp_path.iterdir()) == []


def test_backup_and_rotation(env: dict[str, str], tmp_path: Path) -> None:
    home = tmp_path / "prakta"
    (home / "data" / "agents").mkdir(parents=True)
    (home / "data" / "USER.md").write_text("about me")
    (home / "secrets.json").write_text('{"owner_token": "ptok_e2e"}')

    first = run(env, "backup", "--keep", "1")
    assert first.returncode == 0, first.stderr
    backup = made(first)
    assert backup.parent == home / "backups"
    assert (backup / "database.dump").read_bytes()[:5] == b"PGDMP"
    with tarfile.open(backup / "data.tar.gz") as archive:
        assert "data/USER.md" in archive.getnames()
    assert stat.S_IMODE((backup / "secrets.json").stat().st_mode) == 0o600

    while time.strftime("%S", time.gmtime()) == backup.name[13:15]:
        time.sleep(0.1)  # a backup is named by the second it started
    second = run(env, "backup", "--keep", "1")
    assert second.returncode == 0, second.stderr
    assert [path.name for path in (home / "backups").iterdir()] == [made(second).name]
