"""``prakta-machine install``: the unit, its environment, join and restart rules."""

from __future__ import annotations

import stat
from collections.abc import Sequence
from pathlib import Path

import pytest

from prakta_machine.cli import main
from prakta_machine.install import install


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def environ(home: Path) -> dict[str, str]:
    return {
        "XDG_CONFIG_HOME": str(home / "config"),
        "PATH": "/opt/tools/bin:/usr/bin",
        "HTTPS_PROXY": "http://proxy.example:3128",
        "PRAKTA_DATABASE_URL": "postgresql://not-for-the-daemon",
    }


class Systemctl:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> int:
        self.calls.append(list(args))
        return 0


def test_unit_and_environment(home: Path) -> None:
    systemctl = Systemctl()
    exe = home / "tools" / "prakta-machine"
    assert install(join=None, environ=environ(home), executable=exe, systemctl=systemctl) == 0

    unit = (home / "config" / "systemd" / "user" / "prakta-machine.service").read_text()
    assert f"ExecStart={exe} run\n" in unit
    assert "KillMode=process\n" in unit
    assert f"EnvironmentFile={home / '.prakta' / 'machine' / 'env'}\n" in unit
    assert "Restart=always" in unit and "WantedBy=default.target" in unit
    env_path = home / ".prakta" / "machine" / "env"
    env = env_path.read_text()
    assert 'PATH="/opt/tools/bin:/usr/bin"' in env and "HTTPS_PROXY=" in env
    assert "PRAKTA_DATABASE_URL" not in env
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600
    assert systemctl.calls == [
        ["daemon-reload"],
        ["enable", "prakta-machine.service"],
        ["restart", "prakta-machine.service"],
    ]

    again = Systemctl()
    assert install(join=None, environ=environ(home), executable=exe, systemctl=again) == 0
    assert again.calls == [
        ["enable", "prakta-machine.service"],
        ["start", "prakta-machine.service"],
    ]


def test_join_restarts_the_daemon(home: Path) -> None:
    exe = home / "prakta-machine"
    install(join=None, environ=environ(home), executable=exe, systemctl=Systemctl())
    joined: list[bool] = []
    systemctl = Systemctl()

    def join() -> int:
        joined.append(True)
        return 0

    install(join=join, environ=environ(home), executable=exe, systemctl=systemctl)
    assert joined == [True]
    assert ["restart", "prakta-machine.service"] in systemctl.calls


def test_failed_join_stops_the_install(home: Path) -> None:
    systemctl = Systemctl()
    code = install(
        join=lambda: 3, environ=environ(home), executable=home / "x", systemctl=systemctl
    )
    assert code == 3
    assert systemctl.calls == []
    assert not (home / "config").exists()


def test_dry_run_changes_nothing(home: Path) -> None:
    printed: list[str] = []
    systemctl = Systemctl()
    code = install(
        join=lambda: 1,
        dry_run=True,
        environ=environ(home),
        executable=home / "prakta-machine",
        systemctl=systemctl,
        echo=printed.append,
    )

    assert code == 0
    assert systemctl.calls == []
    assert sorted(path.name for path in home.iterdir()) == []
    text = "\n".join(printed)
    assert "would join the server" in text
    assert "    KillMode=process" in text
    assert "would run systemctl --user restart prakta-machine.service" in text


def test_cli_install_joins_and_saves_credentials(home: Path) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["install", "--dry-run", "--server", "http://127.0.0.1:1", "--token", "abcdef0123"])
    assert exited.value.code == 0
    assert not (home / ".prakta").exists()

    with pytest.raises(SystemExit) as exited:
        main(["install", "--server", "http://127.0.0.1:1"])
    assert exited.value.code == 2
