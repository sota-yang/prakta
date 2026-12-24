"""Upgrade, health-driven rollback, the rehearsal and the self-upgrade gate."""

from __future__ import annotations

import json
from importlib.metadata import version
from types import SimpleNamespace
from typing import Any

import pytest

from prakta.db import Database
from prakta.ops import (
    InstallOptions,
    OpsError,
    OpsToolsExtension,
    RollbackNotVerified,
    SelfUpgradeDisabled,
    Version,
)

from .conftest import Machine, commit, git


def record(machine: Machine, name: str) -> dict[str, Any]:
    return json.loads((machine.home / "ops" / f"{name}.json").read_text())


async def installed(machine: Machine, db: Database) -> str:
    """Install at v1, then commit v2 in place; returns v1's commit."""
    await machine.ops(db).install(InstallOptions())
    v1 = git(machine.checkout, "rev-parse", "HEAD")
    commit(machine.checkout, "v2")
    machine.runner.calls.clear()
    return v1


def at(machine: Machine, sha: str) -> bool:
    return git(machine.checkout, "rev-parse", "HEAD") == sha


async def test_healthy_upgrade_restarts_only_the_server(machine: Machine, db: Database) -> None:
    v1 = await installed(machine, db)
    v2 = git(machine.checkout, "rev-parse", "HEAD")

    upgraded = await machine.ops(db).upgrade()

    assert upgraded == Version("commit", v2)
    assert git(machine.checkout, "symbolic-ref", "--short", "HEAD") == "main"  # still attached
    runner = machine.runner
    assert runner.ran("uv", "sync", "--locked")
    assert runner.ran("systemctl") == [["systemctl", "--user", "restart", "prakta.service"]]
    assert not any("prakta-machine" in " ".join(call) for call in runner.calls)
    assert runner.ran("docker", "run") or runner.ran("pg_dump")  # the pre-upgrade dump
    upgrade = record(machine, "upgrade")
    assert upgrade["status"] == "done"
    assert upgrade["previous"] == {"kind": "commit", "ref": v1}
    assert upgrade["target"] == {"kind": "commit", "ref": v2}
    assert (machine.home / "backups").joinpath(upgrade["backup"]).is_dir()
    assert upgrade["backup"].endswith("-pre-upgrade")
    assert record(machine, "install")["good"] == {"kind": "commit", "ref": v2}


async def test_unhealthy_upgrade_rolls_back(machine: Machine, db: Database) -> None:
    v1 = await installed(machine, db)
    machine.healthy = lambda: at(machine, v1)

    with pytest.raises(OpsError, match=f"rolled back to {v1[:12]}"):
        await machine.ops(db).upgrade()

    runner = machine.runner
    steps = [
        call[:4]
        for call in runner.calls
        if call[0] in ("systemctl", "uv") or "pg_restore" in call or "psql" in call
    ]
    restore = next(call for call in runner.calls if "pg_restore" in call)
    drop = next(call for call in runner.calls if "psql" in call)
    assert "--single-transaction" in restore and "--clean" in restore
    assert any("DROP SCHEMA" in arg for arg in drop)
    assert [step[:3] for step in steps if step[0] == "systemctl"] == [
        ["systemctl", "--user", "restart"],
        ["systemctl", "--user", "stop"],
        ["systemctl", "--user", "start"],
    ]
    assert runner.calls.index(drop) < runner.calls.index(restore)
    assert at(machine, v1)
    upgrade = record(machine, "upgrade")
    assert upgrade["status"] == "rolled_back"
    assert "api/health" in upgrade["error"]
    assert record(machine, "install")["good"] == {"kind": "commit", "ref": v1}

    with pytest.raises(OpsError, match="nothing to roll back"):
        await machine.ops(db).rollback()


async def test_failed_rollback_is_reported(machine: Machine, db: Database) -> None:
    await installed(machine, db)
    machine.healthy = lambda: False

    with pytest.raises(OpsError, match="does not answer either"):
        await machine.ops(db).upgrade()
    assert record(machine, "upgrade")["status"] == "rollback_failed"


async def test_failed_install_step_rolls_back(machine: Machine, db: Database) -> None:
    v1 = await installed(machine, db)
    machine.runner.answer("uv", "sync", returncode=1, once=True)

    with pytest.raises(OpsError, match="rolled back"):
        await machine.ops(db).upgrade()
    assert at(machine, v1)
    assert record(machine, "upgrade")["status"] == "rolled_back"


async def test_rollback_that_cannot_reinstall_keeps_the_database(
    machine: Machine, db: Database
) -> None:
    await installed(machine, db)
    machine.runner.answer("uv", "sync", returncode=1)

    with pytest.raises(OpsError, match=r"rollback to \w+ failed"):
        await machine.ops(db).upgrade()
    assert not any("pg_restore" in call for call in machine.runner.calls)
    assert record(machine, "upgrade")["status"] == "rollback_failed"


async def test_explicit_rollback_after_a_good_upgrade(machine: Machine, db: Database) -> None:
    v1 = await installed(machine, db)
    await machine.ops(db).upgrade()

    assert await machine.ops(db).rollback() == Version("commit", v1)
    assert at(machine, v1)
    assert record(machine, "upgrade")["status"] == "rolled_back"


async def test_upgrade_refuses_a_dirty_checkout(machine: Machine, db: Database) -> None:
    await installed(machine, db)
    (machine.checkout / "VERSION").write_text("local edit")

    with pytest.raises(OpsError, match="uncommitted changes"):
        await machine.ops(db).upgrade()
    assert not machine.runner.ran("systemctl")


async def test_nothing_to_upgrade(machine: Machine, db: Database) -> None:
    await machine.ops(db).install(InstallOptions())
    machine.runner.calls.clear()

    await machine.ops(db).upgrade()
    assert not machine.runner.ran("systemctl")
    assert "nothing to upgrade" in machine.runner.text()


async def test_upgrade_to_a_named_commit(machine: Machine, db: Database) -> None:
    v1 = await installed(machine, db)
    v2 = git(machine.checkout, "rev-parse", "HEAD")
    git(machine.checkout, "checkout", "-q", "--detach", v1)

    assert await machine.ops(db).upgrade(v2[:8]) == Version("commit", v2)
    assert at(machine, v2)


async def test_package_install_records_the_package_version(machine: Machine, db: Database) -> None:
    machine.package = True
    await machine.ops(db).install(InstallOptions())
    assert record(machine, "install")["good"] == {"kind": "package", "ref": version("prakta")}

    machine.runner.answer(str(machine.root / "venv/bin/python"), stdout="9.9.9\n")
    assert await machine.ops(db).upgrade() == Version("package", "9.9.9")
    python = str(machine.root / "venv/bin/python")
    assert machine.runner.ran("uv", "pip", "install", "--python", python, "--upgrade", "prakta")


async def test_daemon_upgrade_restarts_only_the_daemon(machine: Machine, db: Database) -> None:
    await machine.ops(db).upgrade_daemon()

    assert machine.runner.ran("uv", "tool", "install")
    assert machine.runner.ran("systemctl") == [
        ["systemctl", "--user", "restart", "prakta-machine.service"]
    ]


async def test_self_upgrade_needs_a_verified_rollback(machine: Machine, db: Database) -> None:
    ops = machine.ops(db)
    assert not await ops.self_upgrade_enabled()
    with pytest.raises(RollbackNotVerified):
        await ops.set_self_upgrade_enabled(True)
    with pytest.raises(SelfUpgradeDisabled):
        await ops.request_self_upgrade()
    await ops.set_self_upgrade_enabled(False)

    await ops.install(InstallOptions())
    head = git(machine.checkout, "rev-parse", "HEAD")
    assert await ops.verify_rollback() == Version("commit", head)
    assert record(machine, "upgrade")["backup"].endswith("-rehearsal")
    assert machine.runner.ran("systemctl", "--user", "stop", "prakta.service")
    verified = await ops.rollback_verified()
    assert verified is not None and verified["at"]

    await ops.set_self_upgrade_enabled(True)
    assert await ops.self_upgrade_enabled()
    await ops.request_self_upgrade("v9")
    (started,) = machine.runner.ran("systemd-run")
    assert started[:5] == ["systemd-run", "--user", "--collect", "--unit", "prakta-upgrade"]
    assert f"--property=EnvironmentFile={machine.home / 'prakta.env'}" in started
    assert started[-3:] == ["upgrade", "--to", "v9"]


async def test_the_self_upgrade_tool_refuses_in_conversations_with_outsiders(
    machine: Machine, db: Database
) -> None:
    ops = machine.ops(db)
    await ops.install(InstallOptions())
    await ops.verify_rollback()
    await ops.set_self_upgrade_enabled(True)
    outsiders = {"chat-1"}
    [tool] = OpsToolsExtension(ops, lambda ctx: ctx.root_id in outsiders).tools(None)
    # Noeta reads these before it runs a call.
    assert not tool.read_only and not tool.clearable

    refused = await tool.run({}, SimpleNamespace(root_id="chat-1"))
    assert refused.is_error and "owner's own conversations" in str(refused.content)
    assert machine.runner.ran("systemd-run") == []

    started = await tool.run({}, SimpleNamespace(root_id="dm-1"))
    assert not started.is_error
    assert machine.runner.ran("systemd-run")


async def test_failed_rehearsal_records_nothing(machine: Machine, db: Database) -> None:
    ops = machine.ops(db)
    await ops.install(InstallOptions())
    machine.healthy = lambda: False

    with pytest.raises(OpsError):
        await ops.verify_rollback()
    assert await ops.rollback_verified() is None
    with pytest.raises(RollbackNotVerified):
        await ops.set_self_upgrade_enabled(True)


async def test_upgrade_rebuilds_the_web_shell_of_a_checkout(machine: Machine, db: Database) -> None:
    shell = machine.checkout / "web" / "shell"
    shell.mkdir(parents=True)
    (shell / "package.json").write_text("{}")
    git(machine.checkout, "add", "web")
    commit(machine.checkout, "v1-web")
    await installed(machine, db)

    await machine.ops(db).upgrade()

    runner = machine.runner
    assert runner.ran("pnpm", "install", "--frozen-lockfile")
    assert runner.ran("pnpm", "--filter", "@prakta/shell", "build")
    built = runner.calls.index(["pnpm", "--filter", "@prakta/shell", "build"])
    assert built < runner.calls.index(["systemctl", "--user", "restart", "prakta.service"])
