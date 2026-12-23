"""Market sources, install at pinned commits, update checks and uninstall,
against real local git repositories."""

from __future__ import annotations

import json
import os
import subprocess
import textwrap
from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta.plugins import MarketError, PluginConflict, Plugins
from tests.server.plugins.conftest import start

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


async def shown(plugins: Plugins, name: str) -> str:
    target = prakta_sdk.ViewTarget(place="home")
    return (await plugins.view_data(f"{name}.{name}", target))["data"]["text"]


def view_plugin(directory: Path, name: str, text: str, marker: Path, **manifest: Any) -> None:
    """A plugin with one view whose install scripts would leave ``marker`` if run."""
    (directory / ".noeta-plugin").mkdir(parents=True, exist_ok=True)
    data = {
        "name": name,
        "version": "0.1.0",
        "api": prakta_sdk.API,
        "description": f"{name} from the market",
        "views": [
            {"name": name, "title": name, "places": ["home"], "run": f"{name}_mod:show"},
        ],
        **manifest,
    }
    (directory / ".noeta-plugin" / "plugin.json").write_text(json.dumps(data))
    (directory / f"{name}_mod.py").write_text(
        textwrap.dedent(
            f"""\
            import prakta_sdk


            async def show(ctx, target):
                return prakta_sdk.Markdown(text={text!r})
            """
        )
    )
    script = f"open({str(marker)!r}, 'w').write('ran')\n"
    (directory / "setup.py").write_text(script)
    (directory / "install.sh").write_text(f"#!/bin/sh\ntouch {marker}\n")


@pytest.fixture
def repos(tmp_path: Path) -> dict[str, Any]:
    marker = tmp_path / "ran-an-install-script"
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    view_plugin(remote, "remote", "from the remote repo", marker, title="Remote")
    remote_sha = commit_all(remote, "remote: first")

    market = tmp_path / "market"
    (market / ".claude-plugin").mkdir(parents=True)
    git(market, "init", "-q", "-b", "main")
    view_plugin(
        market / "plugins" / "hello",
        "hello",
        "v1",
        marker,
        title="Hello",
        kind="connection",
        secrets=[{"key": "HELLO_TOKEN", "title": "Token", "required": True}],
        settings=[{"key": "name", "title": "Name", "type": "string", "default": "you"}],
    )
    view_plugin(market / "plugins" / "other", "other", "other", marker)
    listing = {
        "name": "Team Plugins",
        "owner": {"name": "team"},
        "plugins": [
            {"name": "hello", "source": "./plugins/hello", "version": "0.0.9"},
            {"name": "other", "source": "./plugins/other"},
            {
                "name": "remote",
                "source": {"source": "url", "url": f"file://{remote}", "sha": remote_sha},
                "version": "1.0.0",
                "prakta": {"kind": "connection", "title": "Remote view"},
            },
            {
                "name": "floating",
                "source": {"source": "url", "url": f"file://{remote}", "ref": "main"},
            },
        ],
    }
    (market / ".claude-plugin" / "marketplace.json").write_text(json.dumps(listing))
    first = commit_all(market, "market: first")
    return {"market": market, "remote": remote, "marker": marker, "first": first}


async def test_install_copies_the_pinned_commit_and_runs_nothing(
    make_plugins: Any, repos: dict[str, Any], data_dir: Path
) -> None:
    plugins: Plugins = make_plugins()
    await start(plugins)
    source = await plugins.add_market(str(repos["market"]))
    assert source["id"] == "team-plugins"
    assert source["entries_count"] == 4
    assert source["head_commit"] == repos["first"]
    assert [s["id"] for s in await plugins.list_markets()] == ["team-plugins"]

    entries = {e["plugin"]: e for e in await plugins.list_market_entries()}
    hello = entries["hello"]
    assert hello["id"] == "team-plugins:hello"
    assert (hello["name"], hello["kind"], hello["version"]) == ("Hello", "connection", "0.1.0")
    assert hello["source_commit"] == repos["first"]
    assert hello["needs"] == [{"key": "HELLO_TOKEN", "title": "Token", "kind": "secret"}]
    assert hello["installed"] is False and hello["error"] is None
    assert entries["remote"]["name"] == "Remote view"
    assert (
        entries["floating"]["error"]
        == "the entry pins no full commit sha (its ref 'main' can move)"
    )
    assert [e["plugin"] for e in await plugins.list_market_entries(kind="capability")] == [
        "floating"
    ]
    assert [e["plugin"] for e in await plugins.list_market_entries(q="remote")] == ["remote"]

    # The market moves on after it was read: the entry stays pinned.
    module = repos["market"] / "plugins" / "hello" / "hello_mod.py"
    module.write_text(module.read_text().replace("'v1'", "'v2'"))
    commit_all(repos["market"], "hello: say v2")

    result = await plugins.install("team-plugins:hello")
    assert result["needs_configuration"] is True
    assert result["card_added"] is True
    plugin = result["plugin"]
    assert (plugin["source"], plugin["market"], plugin["source_commit"]) == (
        "market",
        "team-plugins",
        repos["first"],
    )
    assert await shown(plugins, "hello") == "v1"

    installed = data_dir / "plugins" / "hello"
    assert (installed / "setup.py").is_file() and (installed / "install.sh").is_file()
    assert not (installed / ".git").exists()
    assert not repos["marker"].exists()

    listed = await plugins.list_market_entries()
    assert listed[-1]["plugin"] == "hello" and listed[-1]["installed"] is True
    with pytest.raises(PluginConflict):
        await plugins.install("team-plugins:hello")
    with pytest.raises(MarketError, match="pins no full commit"):
        await plugins.install("team-plugins:floating")

    # A restart finds the directory and keeps it a market install.
    restarted: Plugins = make_plugins()
    await start(restarted)
    again = await restarted.get("hello")
    assert again["source"] == "market" and again["source_commit"] == repos["first"]


async def test_check_update_shows_what_changed_and_update_installs_it(
    make_plugins: Any, repos: dict[str, Any]
) -> None:
    plugins: Plugins = make_plugins()
    await start(plugins)
    await plugins.add_market(str(repos["market"]))
    await plugins.install("team-plugins:hello")
    nothing = await plugins.check_update("hello")
    assert nothing == {"current_version": "0.1.0", "current_commit": repos["first"], "update": None}

    module = repos["market"] / "plugins" / "hello" / "hello_mod.py"
    module.write_text(module.read_text().replace("'v1'", "'v2'"))
    manifest_path = repos["market"] / "plugins" / "hello" / ".noeta-plugin" / "plugin.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["secrets"].append({"key": "EXTRA_TOKEN", "title": "Extra token"})
    manifest_path.write_text(json.dumps(manifest))
    newer = commit_all(repos["market"], "hello: say v2")
    (repos["market"] / "plugins" / "other" / "other_mod.py").write_text("# unrelated\n")
    commit_all(repos["market"], "other: unrelated")

    checked = await plugins.check_update("hello")
    update = checked["update"]
    assert update["commit"] == newer
    assert update["note"] == "hello: say v2"
    assert [c["subject"] for c in update["log"]] == ["hello: say v2"]
    assert "hello_mod.py" in update["diffstat"]
    assert "other_mod.py" not in update["diffstat"]
    (listed,) = await plugins.list_installed()
    gives = listed["update"].pop("gives")
    assert listed["update"] == {"version": "0.1.0", "commit": newer, "note": "hello: say v2"}
    # The trust prompt for the update lists the new version's declarations,
    # not the installed ones.
    assert gives == update["gives"]
    assert {"what": "Secret", "detail": "Token、Extra token"} in gives
    assert "Extra token" not in json.dumps(listed["sections"], ensure_ascii=False)
    assert await shown(plugins, "hello") == "v1"

    async with plugins.db.transaction() as conn:
        await conn.execute(
            "UPDATE prakta.markets SET entries ="
            " (SELECT jsonb_agg(e - 'gives') FROM jsonb_array_elements(entries) AS e)"
        )
    (stale,) = await plugins.list_installed()
    assert "gives" not in stale["update"]

    updated = await plugins.update("hello")
    assert updated["source_commit"] == newer and updated["update"] is None
    assert await shown(plugins, "hello") == "v2"
    assert (await plugins.check_update("hello"))["update"] is None


async def test_failed_update_restores_the_previous_directory_and_reports_the_error(
    make_plugins: Any, repos: dict[str, Any], data_dir: Path
) -> None:
    plugins: Plugins = make_plugins()
    await start(plugins)
    await plugins.add_market(str(repos["market"]))
    installed = await plugins.install("team-plugins:hello")
    old_commit = installed["plugin"]["source_commit"]

    module = repos["market"] / "plugins" / "hello" / "hello_mod.py"
    module.write_text(module.read_text() + "\nraise RuntimeError('broken new version')\n")
    await plugins.check_update("hello")
    newer = commit_all(repos["market"], "hello: deliberately broken")

    updated = await plugins.update("hello")
    assert updated["loaded"] is True
    assert updated["error"] is True
    assert updated["source_commit"] == old_commit
    assert updated["update"]["commit"] == newer
    assert updated["restart_required"] is True
    assert any(
        "update:" in p and "RuntimeError: broken new version" in p for p in updated["problems"]
    )
    assert any("previous version was restored" in (u["note"] or "") for u in [updated["update"]])
    assert "restart" in (updated["update"]["note"] or "").lower()
    assert await shown(plugins, "hello") == "v1"
    restored = data_dir / "plugins" / "hello" / "hello_mod.py"
    assert "broken new version" not in restored.read_text()


async def test_a_repository_entry_installs_from_its_own_repo(
    make_plugins: Any, repos: dict[str, Any]
) -> None:
    plugins: Plugins = make_plugins()
    await start(plugins)
    await plugins.add_market(str(repos["market"]))
    result = await plugins.install("team-plugins:remote")
    assert result["plugin"]["source_url"] == f"file://{repos['remote']}"
    assert result["needs_configuration"] is False
    assert await shown(plugins, "remote") == "from the remote repo"


async def test_uninstall_removes_code_settings_and_secrets_but_not_bundled(
    make_plugins: Any, repos: dict[str, Any], data_dir: Path, installed_distribution: Path
) -> None:
    plugins: Plugins = make_plugins(entry_points=None)
    await start(plugins)
    await plugins.add_market(str(repos["market"]))
    await plugins.install("team-plugins:hello")
    await plugins.update_settings("hello", {"HELLO_TOKEN": "tok", "name": "me"})

    await plugins.uninstall("hello")
    assert not (data_dir / "plugins" / "hello").exists()
    with pytest.raises(KeyError):
        await plugins.get("hello")
    assert await plugins.auth.plugin_secrets("hello").keys() == []
    entry = await plugins.market_entry("team-plugins:hello")
    assert entry["installed"] is False

    with pytest.raises(PluginConflict, match="disable it instead"):
        await plugins.uninstall("fake_kinds")
    assert (await plugins.disable("fake_kinds"))["enabled"] is False

    # Reinstalling starts from defaults.
    await plugins.install("team-plugins:hello")
    assert (await plugins.settings("hello"))["values"] == {"name": "you"}


@pytest.mark.parametrize(
    "url", ["http://example.com/m.git", "git://example.com/m.git", "-uploadpack=x", "market"]
)
async def test_unsafe_market_urls_are_refused(make_plugins: Any, url: str) -> None:
    plugins: Plugins = make_plugins()
    with pytest.raises(MarketError):
        await plugins.add_market(url)


async def test_markets_by_name_and_sync_errors(make_plugins: Any, repos: dict[str, Any]) -> None:
    plugins: Plugins = make_plugins()
    await start(plugins)
    await plugins.add_market(str(repos["market"]))
    with pytest.raises(PluginConflict):
        await plugins.add_market(f"file://{repos['market']}")

    (repos["market"] / ".claude-plugin" / "marketplace.json").write_text("{not json")
    commit_all(repos["market"], "break the listing")
    with pytest.raises(MarketError, match="not JSON"):
        await plugins.sync_market("team-plugins")
    (source,) = await plugins.list_markets()
    assert source["error"].startswith(str(repos["market"]))
    assert source["entries_count"] == 4  # the last good listing stays

    await plugins.remove_market("team-plugins")
    assert await plugins.list_markets() == []
    with pytest.raises(KeyError):
        await plugins.sync_market("team-plugins")
