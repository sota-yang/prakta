"""The projects block through a real daemon: every git/file call crosses the socket."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from prakta.machines import Machines
from prakta.projects import ProjectError, Projects
from tests.server.machines.harness import DaemonHarness, ServerHarness, start_daemon

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def run_git(cwd: Path, *args: str) -> str:
    env = {**GIT_ENV, "HOME": str(cwd)}
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
    )
    return done.stdout


def make_repo(path: Path, files: dict[str, str] | None = None) -> Path:
    path.mkdir(parents=True)
    run_git(path, "init", "-q", "-b", "main")
    for name, content in (files or {"README.md": "# app\n"}).items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(content)
    run_git(path, "add", "-A")
    run_git(path, "commit", "-q", "-m", "initial")
    return path


def commit_all(path: Path, message: str) -> None:
    run_git(path, "add", "-A")
    run_git(path, "commit", "-q", "-m", message)


async def add_project(projects: Projects, daemon: DaemonHarness, path: Path) -> dict:
    return await projects.create_project({"machine_id": daemon.machine_id, "path": str(path)})


# -------------------------------------------------------------------- add


async def test_add_existing_path(projects: Projects, daemon: DaemonHarness) -> None:
    repo = make_repo(daemon.home / "code" / "app")
    (repo / "sub").mkdir()
    project = await projects.create_project(
        {"machine_id": daemon.machine_id, "path": "~/code/app/sub", "check_command": "make check"}
    )
    assert project["id"] == "app"
    assert project["path"] == str(repo)
    assert project["default_branch"] == "main"
    assert project["label"] == "app"
    assert project["check_command"] == "make check"
    assert project["machine_name"] == "test box"
    assert [p["id"] for p in await projects.list_projects()] == ["app"]

    with pytest.raises(ProjectError) as raised:
        await add_project(projects, daemon, repo)
    assert raised.value.code == "conflict"
    (daemon.home / "plain").mkdir()
    with pytest.raises(ProjectError) as raised:
        await add_project(projects, daemon, daemon.home / "plain")
    assert raised.value.code == "invalid"
    with pytest.raises(ProjectError) as raised:
        await add_project(projects, daemon, daemon.home / "missing")
    assert raised.value.code == "not_found"


async def test_add_new_empty_repo(projects: Projects, daemon: DaemonHarness) -> None:
    project = await projects.create_project(
        {"machine_id": daemon.machine_id, "mode": "new", "id": "fresh"}
    )
    path = daemon.home / "prakta-projects" / "fresh"
    assert project["path"] == str(path)
    assert project["default_branch"] == "main"
    assert run_git(path, "log", "--format=%s").split("\n")[0] == "Initial commit"

    with pytest.raises(ProjectError) as raised:
        await projects.create_project(
            {"machine_id": daemon.machine_id, "mode": "new", "id": "fresh"}
        )
    assert raised.value.code == "conflict"


async def test_add_by_cloning(tmp_path: Path, projects: Projects, daemon: DaemonHarness) -> None:
    source = make_repo(tmp_path / "src" / "lib", {"lib.py": "x = 1\n"})
    bare = tmp_path / "remote" / "lib.git"
    run_git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    project = await projects.create_project(
        {"machine_id": daemon.machine_id, "remote_url": str(bare)}
    )
    path = daemon.home / "prakta-projects" / "lib"
    assert (project["id"], project["path"], project["remote_url"]) == ("lib", str(path), str(bare))
    assert (path / "lib.py").read_text() == "x = 1\n"


async def test_scan_home_for_repos(projects: Projects, daemon: DaemonHarness) -> None:
    home = daemon.home
    for repo in (
        "code/app",
        "code/tools",
        ".config/dotfiles",
        "node_modules/pkg",
        "deep/a/b/c",
        "deep/a/b/c2/d",
    ):
        make_repo(home / repo)
    await add_project(projects, daemon, home / "code" / "app")

    candidates = await projects.scan_candidates(daemon.machine_id)
    assert all(c.pop("last_commit_at")[:4].isdigit() for c in candidates)
    assert candidates == [
        {"path": str(home / "code" / "tools"), "name": "tools", "parent": "~/code"},
        {"path": str(home / "deep" / "a" / "b" / "c"), "name": "c", "parent": "~/deep/a/b"},
    ]


async def test_scan_skips_added_repos_seen_through_a_symlink(
    projects: Projects, daemon: DaemonHarness, tmp_path: Path
) -> None:
    home = daemon.home
    make_repo(home / "code" / "app")
    make_repo(home / "code" / "tools")
    await add_project(projects, daemon, home / "code" / "app")
    alias = tmp_path / "home-alias"
    alias.symlink_to(home, target_is_directory=True)

    candidates = await projects.scan_candidates(daemon.machine_id, root=str(alias))
    assert [c["name"] for c in candidates] == ["tools"]


async def test_same_name_projects_get_short_ids(projects: Projects, daemon: DaemonHarness) -> None:
    first = await add_project(projects, daemon, make_repo(daemon.home / "code" / "app"))
    second = await add_project(projects, daemon, make_repo(daemon.home / "work" / "app"))
    assert first["id"] == "app"
    assert second["id"] == f"app-{second['short_id']}"
    labels = {p["id"]: p["label"] for p in await projects.list_projects()}
    assert labels == {first["id"]: "app (~/code)", second["id"]: "app (~/work)"}
    roots = {p["worktrees_root"] for p in await projects.list_projects()}
    assert roots == {
        f"{daemon.home}/.prakta/worktrees/app-{first['short_id']}",
        f"{daemon.home}/.prakta/worktrees/app-{second['short_id']}",
    }


# ------------------------------------------------------------- branches


async def test_branch_worktree_copies_worktreeinclude(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(
        daemon.home / "code" / "app",
        {
            "README.md": "# app\n",
            ".gitignore": ".env\nsecrets/\nscratch.txt\n",
            ".worktreeinclude": ".env\nsecrets/\n",
        },
    )
    (repo / ".env").write_text("TOKEN=1\n")
    (repo / "secrets").mkdir()
    (repo / "secrets" / "key.txt").write_text("k\n")
    (repo / "scratch.txt").write_text("not listed\n")
    project = await add_project(projects, daemon, repo)

    branch = await projects.create_branch(project["id"], "fix/502")
    worktree = Path(project["worktrees_root"]) / "fix" / "502"
    assert branch["id"] == "app/fix/502"
    assert branch["worktree_path"] == str(worktree)
    assert (
        worktree.parent.parent
        == daemon.home / ".prakta" / "worktrees" / f"app-{project['short_id']}"
    )
    assert (worktree / ".env").read_text() == "TOKEN=1\n"
    assert (worktree / "secrets" / "key.txt").read_text() == "k\n"
    assert not (worktree / "scratch.txt").exists()
    assert run_git(worktree, "branch", "--show-current").strip() == "fix/502"
    assert [b["name"] for b in await projects.list_branches(project["id"])] == ["fix/502"]
    assert (await projects.get_project(project["id"]))["idle_branch_names"] == ["fix/502"]

    with pytest.raises(ProjectError) as raised:
        await projects.create_branch(project["id"], "fix/502")
    assert raised.value.code == "conflict"
    with pytest.raises(ProjectError) as raised:
        await projects.create_branch(project["id"], "bad..name")
    assert raised.value.code == "invalid"


async def test_a_branch_git_already_has_gets_a_worktree(
    tmp_path: Path, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "app.py").write_text("v = 2\n")
    commit_all(repo, "feature work")
    feature_head = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "branch", "elsewhere")
    owner_tree = tmp_path / "owner-tree"
    run_git(repo, "worktree", "add", "-q", str(owner_tree), "elsewhere")
    project = await add_project(projects, daemon, repo)

    branch = await projects.create_branch(project["id"], "feature")
    worktree = Path(branch["worktree_path"])
    assert worktree == Path(project["worktrees_root"]) / "feature"
    assert (worktree / "app.py").read_text() == "v = 2\n"
    assert branch["head_sha"] == feature_head
    assert branch["base_sha"] == run_git(repo, "rev-parse", "main").strip()
    assert run_git(repo, "branch", "--show-current").strip() == "main"

    # Checked out in a worktree of its own already: that directory is used.
    adopted = await projects.create_branch(project["id"], "elsewhere")
    assert adopted["worktree_path"] == str(owner_tree)

    with pytest.raises(ProjectError) as raised:
        await projects.create_branch(project["id"], "main")
    assert raised.value.code == "conflict" and "main checkout" in raised.value.message
    with pytest.raises(ProjectError) as raised:
        await projects.create_branch(project["id"], "feature")
    assert raised.value.code == "conflict"

    result = await projects.merge_branch(branch["id"])
    assert result["merged"] is True
    assert (repo / "app.py").read_text() == "v = 2\n"


@pytest.mark.parametrize("end", ["merge", "delete"])
async def test_an_adopted_worktree_and_its_branch_outlive_the_merge_or_delete(
    end: str, tmp_path: Path, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    owner_tree = tmp_path / "owner-tree"
    run_git(repo, "worktree", "add", "-q", "-b", "mine", str(owner_tree))
    (owner_tree / "app.py").write_text("v = 2\n")
    commit_all(owner_tree, "my work")
    head = run_git(owner_tree, "rev-parse", "HEAD").strip()
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "mine")
    assert branch["worktree_path"] == str(owner_tree)

    if end == "merge":
        result = await projects.merge_branch(branch["id"])
        assert result["merged"] is True
        # The base still moves.
        assert (repo / "app.py").read_text() == "v = 2\n"
    else:
        await projects.delete_branch(branch["id"])
    assert await projects.list_branches(project["id"]) == []
    assert (owner_tree / "app.py").read_text() == "v = 2\n"
    assert run_git(repo, "rev-parse", "mine").strip() == head
    assert str(owner_tree) in run_git(repo, "worktree", "list")

    # A branch Prakta made itself is still cleaned up.
    made = await projects.create_branch(project["id"], "made")
    await projects.delete_branch(made["id"])
    assert not Path(made["worktree_path"]).exists()
    assert run_git(repo, "branch", "--list", "made") == ""


@pytest.mark.parametrize("end", ["merge", "delete"])
async def test_a_branch_git_already_had_outlives_its_prakta_worktree(
    end: str, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    run_git(repo, "checkout", "-q", "-b", "wip")
    (repo / "app.py").write_text("v = 2\n")
    commit_all(repo, "unmerged work")
    head = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "checkout", "-q", "main")
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "wip")

    if end == "merge":
        assert (await projects.merge_branch(branch["id"]))["merged"] is True
    else:
        await projects.delete_branch(branch["id"])
    assert not Path(branch["worktree_path"]).exists()
    assert run_git(repo, "rev-parse", "wip").strip() == head


async def test_diff_files_and_facts_include_uncommitted_work(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(
        daemon.home / "code" / "app",
        {"a.py": "one\ntwo\nthree\n", "b.py": "b\n", "gone.py": "bye\n"},
    )
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "work")
    worktree = Path(branch["worktree_path"])
    (worktree / "a.py").write_text("one\nTWO\nthree\n")
    commit_all(worktree, "edit a")
    (worktree / "b.py").write_text("b\nmore\n")
    (worktree / "new.py").write_text("fresh\n")
    (worktree / "gone.py").unlink()

    diff = await projects.diff(branch["id"])
    by_path = {f["path"]: f for f in diff["files"]}
    assert {p: f["status"] for p, f in by_path.items()} == {
        "a.py": "modified",
        "b.py": "modified",
        "gone.py": "deleted",
        "new.py": "added",
    }
    assert (diff["added"], diff["removed"]) == (3, 2)
    assert [(h["type"], h["text"]) for h in by_path["a.py"]["hunks"]] == [
        ("hunk", "@@ -1,3 +1,3 @@"),
        ("context", " one"),
        ("remove", "-two"),
        ("add", "+TWO"),
        ("context", " three"),
    ]
    assert by_path["a.py"]["hunks"][3]["new_line"] == 2

    tree = await projects.branch_files(branch["id"])
    statuses = {node["path"]: node["status"] for node in tree["tree"]}
    assert statuses == {
        "a.py": "modified",
        "b.py": "modified",
        "gone.py": "deleted",
        "new.py": "added",
    }

    content = await projects.branch_file(branch["id"], "b.py")
    assert content["changed_lines"] == [2]
    assert content["language"] == "python"
    assert content["lines"] == [
        {"n": 1, "text": "b", "changed": False},
        {"n": 2, "text": "more", "changed": True},
    ]
    assert (await projects.branch_file(branch["id"], "new.py"))["changed_lines"] == [1]
    with pytest.raises(ProjectError):
        await projects.branch_file(branch["id"], "../outside")

    saved = await projects.write_branch_file(branch["id"], "c.txt", "hi\n")
    assert saved["changed_lines"] == [1] and (worktree / "c.txt").read_text() == "hi\n"

    facts = await projects.sync_branch_facts(branch["id"])
    assert (facts["ahead"], facts["behind"], facts["dirty"]) == (1, 0, True)
    assert facts["changes"] == {
        "added": "+4",
        "removed": "\u22122",
        "added_count": 4,
        "removed_count": 2,
    }
    assert await projects.read_file(project["id"], "a.py") == "one\ntwo\nthree\n"
    assert [n["name"] for n in (await projects.file_tree(project["id"]))["tree"]] == [
        "a.py",
        "b.py",
        "gone.py",
    ]


async def test_looking_at_a_branch_takes_no_lock(projects: Projects, daemon: DaemonHarness) -> None:
    """Changes are counted behind the owner's back; a commit of theirs at that
    moment must not find the index locked."""
    repo = make_repo(daemon.home / "code" / "app", {"a.py": "one\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "look")
    worktree = Path(branch["worktree_path"])
    index = Path((worktree / ".git").read_text().removeprefix("gitdir: ").strip()) / "index"
    # Git would like to note the file's new time in the index.
    os.utime(worktree / "a.py", (1, 1))
    before = index.stat().st_ino
    await projects.sync_branch_facts(branch["id"])
    await projects.branch_status(branch["id"])
    assert index.stat().st_ino == before
    [seen] = (await projects.branch_files(branch["id"]))["tree"]
    assert (seen["name"], seen["status"]) == ("a.py", None)


async def test_a_repository_s_hooks_see_git_as_the_owner_has_it(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"made.txt": "made\n"})
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\ntouch -t 200101010000 made.txt\ngit diff --exit-code\n")
    hook.chmod(0o755)
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "work")
    (Path(branch["worktree_path"]) / "new.py").write_text("x = 1\n")
    await projects.commit_branch(branch["id"], "Add it")
    subject = run_git(Path(branch["worktree_path"]), "log", "-1", "--format=%s")
    assert subject.strip() == "Add it"


async def test_branch_file_sha_language_names_and_optimistic_save(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(
        daemon.home / "code" / "app",
        {"go.mod": "module example\n", "Makefile": "all:\n\ttrue\n", "Dockerfile": "FROM x\n"},
    )
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "work")
    worktree = Path(branch["worktree_path"])

    go_mod = await projects.branch_file(branch["id"], "go.mod")
    assert go_mod["language"] == "go"
    assert go_mod["sha256"] == hashlib.sha256(b"module example\n").hexdigest()
    assert (await projects.branch_file(branch["id"], "Makefile"))["language"] == "makefile"
    assert (await projects.branch_file(branch["id"], "Dockerfile"))["language"] == "dockerfile"

    # Another session/agent changed the file after the editor loaded it.
    (worktree / "go.mod").write_text("module changed\n")
    current_sha = hashlib.sha256(b"module changed\n").hexdigest()
    with pytest.raises(ProjectError) as exc:
        await projects.write_branch_file(
            branch["id"], "go.mod", "module editor\n", base_sha=go_mod["sha256"]
        )
    assert exc.value.code == "conflict"
    assert exc.value.details["sha"] == current_sha

    # Explicit overwrite bypasses the check.
    saved = await projects.write_branch_file(
        branch["id"], "go.mod", "module editor\n", base_sha=go_mod["sha256"], force=True
    )
    assert saved["content"] == "module editor\n"
    assert saved["sha256"] == hashlib.sha256(b"module editor\n").hexdigest()

    # A matching fingerprint saves normally.
    fresh = await projects.branch_file(branch["id"], "go.mod")
    await projects.write_branch_file(
        branch["id"], "go.mod", "module again\n", base_sha=fresh["sha256"]
    )
    assert (worktree / "go.mod").read_text() == "module again\n"


async def test_default_branch_main_checkout_is_readable_but_not_managed(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "baseapp", {"README.md": "# base\n"})
    project = await add_project(projects, daemon, repo)
    ref = f"{project['id']}/main"

    workspace = await projects.resolve_workspace(ref)
    assert workspace["main_checkout"] is True
    assert workspace["cwd"] == str(repo)

    # File/diff surfaces resolve to the owner's checkout without a branch row.
    content = await projects.branch_file(ref, "README.md")
    assert content["content"] == "# base\n"
    tree = await projects.branch_files(ref)
    assert any(node["path"] == "README.md" for node in tree["tree"])
    diff = await projects.diff(ref)
    assert diff["base"] == "main"

    # Merge/delete refuse the synthetic base rather than touching the checkout.
    with pytest.raises(ProjectError) as exc:
        await projects.delete_branch(ref)
    assert exc.value.code == "invalid"
    with pytest.raises(ProjectError) as exc:
        await projects.merge_branch(ref)
    assert exc.value.code == "invalid"
    # No branch row was created and the owner checkout is intact.
    assert {b["name"] for b in await projects.list_branches(project["id"])} == set()
    assert (repo / "README.md").read_text() == "# base\n"


async def test_base_checkout_follows_live_branch_when_recorded_default_is_stale(
    projects: Projects, daemon: DaemonHarness
) -> None:
    # relaydesk shape: added while sitting on a feature branch that is now an
    # ancestor of the owner's current checkout (main advanced past it).
    repo = make_repo(daemon.home / "code" / "drift", {"README.md": "# main\n"})
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "feature.txt").write_text("feat\n")
    commit_all(repo, "feature work")
    project = await add_project(projects, daemon, repo)
    assert project["default_branch"] == "feature"

    run_git(repo, "checkout", "-q", "main")
    (repo / "main-only.txt").write_text("main ahead\n")
    commit_all(repo, "main advances past feature")

    # The synthetic base workspace is the live checkout (main), not the stale
    # recorded default; its diff is working-tree state only, not main's commits
    # since the old feature point.
    live_ref = f"{project['id']}/main"
    workspace = await projects.resolve_workspace(live_ref)
    assert workspace["main_checkout"] is True
    assert workspace["name"] == "@base"
    assert workspace["live_branch"] == "main"
    diff = await projects.diff(live_ref)
    assert diff["base"] == "main"
    assert diff["added"] == 0 and diff["removed"] == 0

    # A link carrying the stale recorded-default name still resolves to the
    # live checkout instead of resurrecting the bogus branch-to-branch diff.
    stale = await projects.diff(f"{project['id']}/feature")
    assert stale["base"] == "main"
    assert stale["added"] == 0 and stale["removed"] == 0
    row = await projects.main_checkout_row(project)
    assert row == {
        "id": f"{project['id']}/@base",
        "name": "@base",
        "live_branch": "main",
        "base": "main",
        "worktree_path": str(repo),
        "main_checkout": True,
    }


async def test_add_prefers_remote_head_branch_over_checked_out_feature(
    projects: Projects, daemon: DaemonHarness, tmp_path: Path
) -> None:
    source = make_repo(tmp_path / "src" / "lib", {"lib.py": "x = 1\n"})
    bare = tmp_path / "remote" / "lib.git"
    run_git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    clone = daemon.home / "code" / "lib"
    run_git(daemon.home, "clone", "-q", str(bare), str(clone))
    run_git(clone, "checkout", "-q", "-b", "feature")

    project = await projects.create_project({"machine_id": daemon.machine_id, "path": str(clone)})
    assert project["default_branch"] == "main"


async def test_add_prefers_origin_head_trunk_while_on_feature(
    projects: Projects, daemon: DaemonHarness, tmp_path: Path
) -> None:
    source = tmp_path / "src" / "trunkrepo"
    source.mkdir(parents=True)
    run_git(source, "init", "-q", "-b", "trunk")
    (source / "lib.py").write_text("x = 1\n")
    run_git(source, "add", "-A")
    run_git(source, "commit", "-q", "-m", "init")
    bare = tmp_path / "remote" / "trunkrepo.git"
    run_git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    clone = daemon.home / "code" / "trunkrepo"
    run_git(daemon.home, "clone", "-q", str(bare), str(clone))
    run_git(clone, "checkout", "-q", "-b", "feature")

    project = await projects.create_project({"machine_id": daemon.machine_id, "path": str(clone)})
    # The origin/HEAD parse must yield "trunk", not the current "feature".
    assert project["default_branch"] == "trunk"


async def test_add_remote_only_canonical_falls_back_to_a_local_branch(
    projects: Projects, daemon: DaemonHarness, tmp_path: Path
) -> None:
    source = make_repo(tmp_path / "src" / "onlyremote", {"lib.py": "x = 1\n"})
    bare = tmp_path / "remote" / "onlyremote.git"
    run_git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    clone = daemon.home / "code" / "onlyremote"
    run_git(daemon.home, "clone", "-q", str(bare), str(clone))
    run_git(clone, "checkout", "-q", "-b", "feature")
    # origin/main exists but the local main ref is gone; a bare "main" start-point
    # would break merge-base/worktree-add, so the stored default must stay local.
    run_git(clone, "branch", "-D", "main")

    project = await projects.create_project({"machine_id": daemon.machine_id, "path": str(clone)})
    assert project["default_branch"] == "feature"
    # The stored default must still resolve as a base for a new worktree branch.
    branch = await projects.create_branch(project["id"], "next")
    assert branch["name"] == "next"


@pytest.mark.parametrize("method", ["squash", "merge", "rebase"])
async def test_clean_merge_removes_worktree_and_branch(
    method: str, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    worktree = Path(branch["worktree_path"])
    (worktree / "app.py").write_text("v = 2\n")
    commit_all(worktree, "bump v")

    result = await projects.merge_branch(branch["id"], method=method)
    assert result["merged"] is True and result["via"] == "local"
    assert result["commit"] == run_git(repo, "rev-parse", "HEAD").strip()
    assert (repo / "app.py").read_text() == "v = 2\n"
    assert run_git(repo, "status", "--porcelain") == ""
    assert not worktree.exists()
    assert run_git(repo, "branch", "--list", "bump") == ""
    assert await projects.list_branches(project["id"]) == []
    if method == "squash":
        assert run_git(repo, "log", "-1", "--format=%s").strip() == "Merge branch 'bump' (squash)"


@pytest.mark.parametrize("method", ["squash", "merge", "rebase"])
async def test_conflict_aborts_and_reports_files(
    method: str, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n", "ok.py": "x\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    worktree = Path(branch["worktree_path"])
    (worktree / "app.py").write_text("v = 2\n")
    (worktree / "ok.py").write_text("y\n")
    commit_all(worktree, "bump to 2")
    (repo / "app.py").write_text("v = 3\n")
    commit_all(repo, "bump to 3")
    head = run_git(repo, "rev-parse", "HEAD")

    branch_head = run_git(worktree, "rev-parse", "HEAD")

    result = await projects.merge_branch(branch["id"], method=method)
    assert result["merged"] is False
    assert result["conflicts"] == ["app.py"]
    assert run_git(repo, "rev-parse", "HEAD") == head
    assert run_git(repo, "status", "--porcelain") == ""
    assert run_git(worktree, "status", "--porcelain") == ""
    assert run_git(worktree, "rev-parse", "HEAD") == branch_head
    assert worktree.exists()
    assert len(run_git(repo, "worktree", "list").splitlines()) == 2
    assert [p.name for p in worktree.parent.iterdir()] == ["bump"]
    assert [b["name"] for b in await projects.list_branches(project["id"])] == ["bump"]


@pytest.mark.parametrize("method", ["squash", "merge", "rebase"])
async def test_merge_leaves_the_owner_checkout_on_another_branch_alone(
    method: str, projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n", "notes.txt": "a\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    worktree = Path(branch["worktree_path"])
    (worktree / "app.py").write_text("v = 2\n")
    commit_all(worktree, "bump v")
    run_git(repo, "checkout", "-q", "-b", "owner-work")
    (repo / "notes.txt").write_text("half done\n")
    (repo / "scratch.txt").write_text("untracked\n")

    result = await projects.merge_branch(branch["id"], method=method)
    assert result["merged"] is True and result["via"] == "local"
    assert result["commit"] == run_git(repo, "rev-parse", "main").strip()
    assert run_git(repo, "show", "main:app.py") == "v = 2\n"
    assert run_git(repo, "branch", "--show-current").strip() == "owner-work"
    assert (repo / "app.py").read_text() == "v = 1\n"
    assert (repo / "notes.txt").read_text() == "half done\n"
    assert sorted(run_git(repo, "status", "--porcelain").splitlines()) == [
        " M notes.txt",
        "?? scratch.txt",
    ]
    assert not worktree.exists()
    assert run_git(repo, "branch", "--list", "bump") == ""
    assert len(run_git(repo, "worktree", "list").splitlines()) == 1


async def test_merge_refuses_uncommitted_changes(projects: Projects, daemon: DaemonHarness) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    worktree = Path(branch["worktree_path"])
    (worktree / "app.py").write_text("v = 2\n")

    with pytest.raises(ProjectError) as raised:
        await projects.merge_branch(branch["id"])
    assert raised.value.code == "dirty"
    assert raised.value.details == {"branch": ["app.py"]}

    # The owner's checkout has the base checked out with work in progress.
    commit_all(worktree, "bump")
    head = run_git(repo, "rev-parse", "HEAD")
    (repo / "notes.txt").write_text("wip\n")
    with pytest.raises(ProjectError) as raised:
        await projects.merge_branch(branch["id"])
    assert raised.value.code == "dirty"
    assert raised.value.details == {"main": ["notes.txt"]}
    assert "未提交的变更" in raised.value.message
    assert worktree.exists()
    assert run_git(repo, "rev-parse", "HEAD") == head
    assert (repo / "notes.txt").read_text() == "wip\n"


async def test_test_caches_do_not_block_a_merge(projects: Projects, daemon: DaemonHarness) -> None:
    repo = make_repo(daemon.home / "code" / "calc", {"calc.py": "v = 1\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "fix")
    worktree = Path(branch["worktree_path"])
    (worktree / "calc.py").write_text("v = 2\n")
    commit_all(worktree, "fix")
    (worktree / "__pycache__").mkdir()
    (worktree / "__pycache__" / "calc.cpython-313.pyc").write_bytes(b"\0")
    (worktree / ".pytest_cache").mkdir()
    (worktree / ".pytest_cache" / "README.md").write_text("cache\n")

    await projects.merge_branch(branch["id"])
    assert (repo / "calc.py").read_text() == "v = 2\n"


async def test_delete_unmerged_branch(projects: Projects, daemon: DaemonHarness) -> None:
    repo = make_repo(daemon.home / "code" / "app")
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "spike")
    worktree = Path(branch["worktree_path"])
    (worktree / "idea.txt").write_text("maybe\n")
    commit_all(worktree, "idea")
    (worktree / "wip.txt").write_text("uncommitted\n")

    await projects.delete_branch(branch["id"])
    assert not worktree.exists()
    assert run_git(repo, "branch", "--list", "spike") == ""
    assert await projects.list_branches(project["id"]) == []
    with pytest.raises(ProjectError) as raised:
        await projects.get_branch(branch["id"])
    assert raised.value.code == "not_found"


FAKE_GH = """#!/bin/sh
# A stand-in gh: records calls; `pr merge` squash-merges into the bare origin.
echo "$*" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "--version "*) echo "gh version 0.0.0 (fake)" ;;
  "pr view") exit 1 ;;
  "pr create") echo "https://github.com/acme/app/pull/7" ;;
  "pr merge")
    work=$(mktemp -d)
    git clone -q "$FAKE_GH_ORIGIN" "$work/c" && cd "$work/c" &&
      git merge -q --squash "origin/$3" && git commit -q -m "$3 (#7)" &&
      git push -q origin HEAD:main ;;
  *) exit 1 ;;
esac
"""


@pytest.mark.parametrize("existed", [False, True])
async def test_github_connected_merge_goes_through_gh(
    existed: bool, tmp_path: Path, machines: Machines, server: ServerHarness, projects: Projects
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    origin = tmp_path / "origin.git"
    seed = make_repo(tmp_path / "seed", {"app.py": "v = 1\n"})
    run_git(tmp_path, "clone", "-q", "--bare", str(seed), str(origin))
    log = tmp_path / "gh.log"
    daemon = await start_daemon(
        machines,
        server,
        tmp_path / "home",
        path_prefix=bin_dir,
        extra_env={"FAKE_GH_LOG": str(log), "FAKE_GH_ORIGIN": str(origin)},
    )
    try:
        repo = daemon.home / "code" / "app"
        run_git(tmp_path, "clone", "-q", str(origin), str(repo))
        github = "https://github.com/acme/app.git"
        run_git(repo, "remote", "set-url", "origin", github)
        run_git(repo, "config", f"url.{origin}.insteadOf", github)
        if existed:
            run_git(repo, "branch", "bump")
            run_git(repo, "push", "-q", "origin", "bump")
        project = await add_project(projects, daemon, repo)
        branch = await projects.create_branch(project["id"], "bump")
        worktree = Path(branch["worktree_path"])
        (worktree / "app.py").write_text("v = 2\n")
        commit_all(worktree, "bump")

        result = await projects.merge_branch(branch["id"])
        assert result["merged"] is True and result["via"] == "github"
        calls = log.read_text().splitlines()
        assert calls[1].startswith("pr view bump --json ")
        assert calls[2:] == ["pr create --head bump --base main --fill", "pr merge bump --squash"]
        assert (repo / "app.py").read_text() == "v = 2\n"
        assert run_git(repo, "log", "-1", "--format=%s").strip() == "bump (#7)"
        # A branch the owner had before Prakta keeps its remote copy.
        remote = run_git(origin, "branch", "--list", "bump")
        assert (remote.strip() == "bump") if existed else (remote == "")
        assert not worktree.exists()
    finally:
        await daemon.stop()
        daemon.cleanup()


async def test_worktree_files_do_not_follow_symlinks_out(
    projects: Projects, daemon: DaemonHarness
) -> None:
    outside = daemon.home / "secret.txt"
    outside.write_text("secret\n")
    repo = make_repo(daemon.home / "code" / "app", {"a.py": "a\n"})
    (repo / "link").symlink_to(outside)
    (repo / "dir").symlink_to(daemon.home)
    commit_all(repo, "links")
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "work")

    for path in ("link", "dir/secret.txt"):
        with pytest.raises(ProjectError, match="outside the worktree"):
            await projects.branch_file(branch["id"], path)
        with pytest.raises(ProjectError, match="outside the worktree"):
            await projects.write_branch_file(branch["id"], path, "pwned\n")
    assert outside.read_text() == "secret\n"
    assert (await projects.branch_file(branch["id"], "a.py"))["content"] == "a\n"
