"""``prakta install``: the unit files, the dry-run plan and idempotent re-runs."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from prakta.ops import InstallOptions, OpsError

from .conftest import UNREACHABLE, FakeRunner, Machine, git


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


async def test_dry_run_prints_the_plan_and_changes_nothing(machine: Machine) -> None:
    await machine.ops(dry_run=True).install(InstallOptions())

    runner = machine.runner
    head = git(machine.checkout, "rev-parse", "HEAD")
    assert runner.actions == [
        f"record the install in {machine.home / 'ops' / 'install.json'}",
        f"save the database URL in {machine.home / 'secrets.json'}",
        f"create {machine.home / 'data'}",
        f"create the owner token in {machine.home / 'secrets.json'}",
        f"write {machine.home / 'prakta.env'}",
        f"write {machine.units / 'prakta.service'}",
        f"write {machine.units / 'prakta-backup.service'}",
        f"write {machine.units / 'prakta-backup.timer'}",
        "run systemctl --user daemon-reload",
        "run systemctl --user enable prakta.service prakta-backup.timer",
        "run systemctl --user restart prakta.service",
        "run systemctl --user start prakta-backup.timer",
        "run uv tool install --force --reinstall-package prakta-machine "
        f"{machine.checkout}/machine",
        f"run {machine.root}/venv/bin/prakta local-join --server http://127.0.0.1:7820",
        f"run {machine.root}/bin/prakta-machine install --server http://127.0.0.1:7820"
        " --token '<token from local-join>'",
        f"record {head[:12]} as the running version",
    ]
    assert not machine.home.exists()
    assert not machine.units.exists()
    # Only read-only probes ran.
    assert {call[0] for call in runner.calls} <= {"git", "uv"}
    assert runner.ran("uv") == [["uv", "tool", "dir", "--bin"]]
    # The unit bodies are previewed.
    assert f"ExecStart={machine.root}/venv/bin/prakta serve --host 127.0.0.1" in runner.text()


def make_web_shell(machine: Machine) -> Path:
    shell = machine.checkout / "web" / "shell"
    shell.mkdir(parents=True)
    (shell / "package.json").write_text("{}")
    return shell


async def test_install_builds_a_missing_web_shell(machine: Machine) -> None:
    make_web_shell(machine)

    await machine.ops().install(InstallOptions())

    runner = machine.runner
    install = runner.calls.index(["pnpm", "install", "--frozen-lockfile"])
    build = runner.calls.index(["pnpm", "--filter", "@prakta/shell", "build"])
    assert runner.cwds[install] == machine.checkout
    assert runner.cwds[build] == machine.checkout
    restart = runner.calls.index(["systemctl", "--user", "restart", "prakta.service"])
    assert build < restart


async def test_dry_run_plans_the_web_shell_build_without_running_pnpm(machine: Machine) -> None:
    make_web_shell(machine)

    await machine.ops(dry_run=True).install(InstallOptions())

    assert machine.runner.actions[:2] == [
        "run pnpm install --frozen-lockfile",
        "run pnpm --filter @prakta/shell build",
    ]
    assert not machine.runner.ran("pnpm")


async def test_install_skips_an_existing_web_shell_build(machine: Machine) -> None:
    shell = make_web_shell(machine)
    dist = shell / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>")

    await machine.ops().install(InstallOptions())

    assert not machine.runner.ran("pnpm")


async def test_reinstall_restarts_after_building_a_missing_web_shell(machine: Machine) -> None:
    shell = make_web_shell(machine)
    dist = shell / "dist"
    dist.mkdir()
    index = dist / "index.html"
    index.write_text("<html></html>")
    await machine.ops().install(InstallOptions())
    index.unlink()
    machine.runner.calls.clear()
    machine.runner.cwds.clear()

    await machine.ops().install(InstallOptions())

    assert machine.runner.ran("pnpm", "--filter", "@prakta/shell", "build")
    assert machine.runner.ran("systemctl", "--user", "restart", "prakta.service")


async def test_web_shell_build_failure_explains_the_manual_commands(machine: Machine) -> None:
    make_web_shell(machine)
    machine.runner.answer("pnpm", "install", returncode=127)

    with pytest.raises(OpsError) as caught:
        await machine.ops().install(InstallOptions())

    message = str(caught.value)
    assert "Node.js 24+ and pnpm are required" in message
    assert "pnpm install --frozen-lockfile" in message
    assert "pnpm --filter @prakta/shell build" in message


async def test_unit_files(machine: Machine, database_url: str) -> None:
    await machine.ops().install(InstallOptions(host="0.0.0.0", port=7900))

    server = (machine.units / "prakta.service").read_text()
    prakta = machine.root / "venv" / "bin" / "prakta"
    assert f"ExecStart={prakta} serve --host 0.0.0.0 --port 7900\n" in server
    assert f"EnvironmentFile={machine.home / 'prakta.env'}\n" in server
    assert "Restart=on-failure" in server and "WantedBy=default.target" in server
    backup = (machine.units / "prakta-backup.service").read_text()
    assert f"ExecStart={prakta} backup\n" in backup and "Type=oneshot" in backup
    timer = (machine.units / "prakta-backup.timer").read_text()
    assert "OnCalendar=daily" in timer and "Persistent=true" in timer

    env = (machine.home / "prakta.env").read_text()
    assert mode(machine.home / "prakta.env") == 0o600
    assert 'PATH="/usr/bin:/bin"' in env
    assert 'HTTPS_PROXY="http://proxy.example:3128"' in env
    assert f'PRAKTA_HOME="{machine.home}"' in env
    assert "must-not-leak" not in env and database_url not in env

    secrets = json.loads((machine.home / "secrets.json").read_text())
    assert mode(machine.home / "secrets.json") == 0o600
    assert secrets["database_url"] == database_url
    assert secrets["owner_token"].startswith("ptok_")
    assert mode(machine.home / "data") == 0o700


async def test_unit_lines_escape_systemd_specifiers(machine: Machine) -> None:
    machine.bin_dir = machine.root / "my venv" / "100%"
    await machine.ops().install(InstallOptions())

    server = (machine.units / "prakta.service").read_text()
    assert f'ExecStart="{machine.root}/my venv/100%%/prakta" serve' in server


async def test_install_joins_the_daemon_and_prints_the_token_once(machine: Machine) -> None:
    runner = machine.runner
    runner.answer(str(machine.root / "venv/bin/prakta"), "local-join", stdout="join-secret\n")
    await machine.ops().install(InstallOptions())

    token = json.loads((machine.home / "secrets.json").read_text())["owner_token"]
    assert runner.text().count(token) == 1
    daemon = runner.ran(str(machine.root / "bin/prakta-machine"), "install")
    assert daemon == [
        [
            str(machine.root / "bin/prakta-machine"),
            "install",
            "--server",
            "http://127.0.0.1:7820",
            "--token",
            "join-secret",
        ]
    ]
    assert "join-secret" not in runner.text()
    assert runner.ran("systemctl", "--user", "restart", "prakta.service")
    record = json.loads((machine.home / "ops" / "install.json").read_text())
    assert record["port"] == 7820 and record["container"] is None
    assert record["good"]["kind"] == "commit"

    again = FakeRunner()
    again.answers = runner.answers
    machine.runner = again
    await machine.ops().install(InstallOptions())

    assert token not in again.text()
    assert not any(action.startswith("write") for action in again.actions)
    assert not again.ran("systemctl", "--user", "daemon-reload")
    assert not again.ran("systemctl", "--user", "restart", "prakta.service")
    assert again.ran("systemctl", "--user", "start", "prakta.service")


async def test_unhealthy_server_fails_the_install(machine: Machine) -> None:
    machine.healthy = lambda: False
    with pytest.raises(OpsError, match="did not answer"):
        await machine.ops().install(InstallOptions())
    assert not machine.runner.ran(str(machine.root / "venv/bin/prakta"), "local-join")


async def test_no_postgres_offers_a_container(machine: Machine) -> None:
    machine.database_url = "postgresql://localhost/prakta"  # the default: nothing configured
    machine.runner.answer("docker", "container", "inspect", returncode=1)
    await machine.ops(dry_run=True).install(InstallOptions())

    text = machine.runner.text()
    assert "would ask: No Postgres found. Run postgres:16" in text
    volume, run = machine.runner.actions[:2]
    assert volume == "run docker volume create prakta-pgdata"
    assert run.startswith("run docker run --detach --name prakta-postgres --restart unless-stopped")
    assert "--env POSTGRES_PASSWORD --env POSTGRES_DB=prakta" in run
    assert "--volume prakta-pgdata:/var/lib/postgresql/data --publish 127.0.0.1:" in run
    assert "postgres://prakta:" not in text  # the generated password stays hidden


async def test_declined_container_stops_the_install(machine: Machine) -> None:
    machine.database_url = "postgresql://localhost/prakta"
    machine.runner = FakeRunner(confirm=False)
    machine.runner.answer("docker", "container", "inspect", returncode=1)
    with pytest.raises(OpsError, match="--yes"):
        await machine.ops().install(InstallOptions())
    assert not machine.runner.ran("docker", "run")


async def test_no_postgres_and_no_docker_points_at_the_flag(machine: Machine) -> None:
    machine.database_url = "postgresql://localhost/prakta"
    machine.runner.answer("docker", returncode=1)
    with pytest.raises(OpsError, match="--install-postgres"):
        await machine.ops(dry_run=True).install(InstallOptions())


async def test_system_packages_only_with_the_flag(machine: Machine) -> None:
    machine.database_url = "postgresql://localhost/prakta"
    await machine.ops(dry_run=True).install(InstallOptions(install_postgres=True))

    actions = machine.runner.actions
    assert actions[0] == "run sudo apt-get install -y postgresql"
    assert actions[1].startswith("run sudo -u postgres createuser --createdb ")
    assert actions[2] == "create database prakta"
    assert actions[3].startswith("record the install in ")


async def test_unreachable_configured_database_is_an_error(machine: Machine) -> None:
    machine.database_url = UNREACHABLE
    with pytest.raises(OpsError, match="cannot reach Postgres"):
        await machine.ops(dry_run=True).install(InstallOptions())
