"""Workspace title, commit, pull request and status through a real daemon."""

from __future__ import annotations

from pathlib import Path

import pytest

from prakta.machines import Machines
from prakta.projects import ProjectError, Projects
from tests.server.machines.harness import DaemonHarness, ServerHarness, start_daemon

from .test_projects import add_project, commit_all, make_repo, run_git


async def test_workspace_title_is_set_renamed_and_cleared_without_touching_git(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app")
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "work-1a2b", title="  修 额度\n提示 ")
    assert branch["title"] == "修 额度 提示"
    renamed = await projects.rename_workspace(branch["id"], "额度提示")
    assert renamed["title"] == "额度提示" and renamed["name"] == "work-1a2b"
    assert run_git(repo, "branch", "--list", "--format=%(refname:short)", "work-1a2b").strip() == (
        "work-1a2b"
    )
    assert (await projects.list_branches(project["id"]))[0]["title"] == "额度提示"
    cleared = await projects.rename_workspace(branch["id"], "")
    assert cleared["title"] is None
    with pytest.raises(ProjectError) as exc:
        await projects.rename_workspace(f"{project['id']}/@base", "mine")
    assert exc.value.code == "invalid"

    # The title goes with its branch row: a same-name recreation starts untitled.
    await projects.rename_workspace(branch["id"], "旧的")
    await projects.delete_branch(branch["id"])
    again = await projects.create_branch(project["id"], "work-1a2b")
    assert again["title"] is None


async def test_commit_stages_everything_and_refuses_clean_or_busy(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app", {"app.py": "v = 1\n"})
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    worktree = Path(branch["worktree_path"])
    with pytest.raises(ProjectError) as exc:
        await projects.commit_branch(branch["id"], "nothing")
    assert exc.value.code == "clean"

    (worktree / "app.py").write_text("v = 2\n")
    (worktree / "new.py").write_text("x = 1\n")
    (worktree / "__pycache__").mkdir()
    (worktree / "__pycache__" / "app.cpython.pyc").write_text("cache")
    status = await projects.branch_status(branch["id"])
    assert status["dirty_count"] == 2 and status["ahead"] == 0 and status["busy"] is False
    assert status["pr"] is None and status["github"] is False
    diff = await projects.diff(branch["id"])
    assert [f["path"] for f in diff["files"]] == ["app.py", "new.py"]

    busy: list[str] = []

    async def guard(project_id: str, branch_id: str | None) -> None:
        if busy:
            raise ProjectError("busy", "running", {"session_id": busy[0]})

    projects.register_deletion_guard(guard)
    busy.append("w-live")
    assert (await projects.branch_status(branch["id"]))["busy_session_id"] == "w-live"
    with pytest.raises(ProjectError) as exc:
        await projects.commit_branch(branch["id"], "bump")
    assert exc.value.code == "busy"
    busy.clear()

    with pytest.raises(ProjectError) as exc:
        await projects.commit_branch(branch["id"], "   ")
    assert exc.value.code == "invalid"
    result = await projects.commit_branch(branch["id"], "Bump v\n\nand add new.py")
    assert result["files"] == 2 and result["subject"] == "Bump v"
    assert result["commit"] == run_git(worktree, "rev-parse", "HEAD").strip()
    assert result["branch"]["ahead"] == 1 and result["branch"]["dirty"] is False
    committed = run_git(worktree, "show", "--name-only", "--format=", "HEAD").split()
    assert committed == ["app.py", "new.py"]
    status = await projects.branch_status(branch["id"])
    assert status["dirty_count"] == 0 and status["last_commit"]["subject"] == "Bump v"
    with pytest.raises(ProjectError) as exc:
        await projects.commit_branch(f"{project['id']}/@base", "no")
    assert exc.value.code == "invalid"


async def test_base_checkout_status_has_no_branch_facts(
    projects: Projects, daemon: DaemonHarness
) -> None:
    repo = make_repo(daemon.home / "code" / "app")
    project = await add_project(projects, daemon, repo)
    (repo / "notes.md").write_text("wip\n")
    status = await projects.branch_status(f"{project['id']}/@base")
    assert status["main_checkout"] is True and status["dirty_count"] == 1
    assert status["ahead"] is None and status["pr"] is None and status["busy"] is False


FAKE_GH_PR = """#!/bin/sh
# A stand-in gh keeping one pull request in $FAKE_GH_STATE; a .refuse file
# next to it makes `pr merge` fail like branch protection does.
echo "$*" >> "$FAKE_GH_LOG"
state="$FAKE_GH_STATE"
case "$1 $2" in
  "--version "*) echo "gh version 0.0.0 (fake)" ;;
  "pr view") if [ -f "$state" ]; then cat "$state"; else exit 1; fi ;;
  "pr create")
    echo "$4" > "$state.head"
    printf '{"number":7,"url":"https://github.com/acme/app/pull/7","state":"OPEN",' > "$state"
    printf '"title":"%s","isDraft":false,"statusCheckRollup":' "$8" >> "$state"
    printf '[{"__typename":"CheckRun","status":"IN_PROGRESS","conclusion":""}]}' >> "$state"
    echo "https://github.com/acme/app/pull/7" ;;
  "pr merge")
    if [ -f "$state.refuse" ]; then
      echo "base branch policy prohibits the merge" >&2; exit 1
    fi
    head=$(cat "$state.head")
    work=$(mktemp -d)
    git clone -q "$FAKE_GH_ORIGIN" "$work/c" && cd "$work/c" &&
      git merge -q --squash "origin/$head" && git commit -q -m "$head (#7)" &&
      git push -q origin HEAD:main ;;
  *) exit 1 ;;
esac
"""


async def test_open_pr_then_merge_that_pr_and_show_a_refusal(
    tmp_path: Path, machines: Machines, server: ServerHarness, projects: Projects
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH_PR)
    (bin_dir / "gh").chmod(0o755)
    origin = tmp_path / "origin.git"
    seed = make_repo(tmp_path / "seed", {"app.py": "v = 1\n"})
    run_git(tmp_path, "clone", "-q", "--bare", str(seed), str(origin))
    log, state = tmp_path / "gh.log", tmp_path / "pr.json"
    daemon = await start_daemon(
        machines,
        server,
        tmp_path / "home",
        path_prefix=bin_dir,
        extra_env={
            "FAKE_GH_LOG": str(log),
            "FAKE_GH_ORIGIN": str(origin),
            "FAKE_GH_STATE": str(state),
        },
    )
    try:
        repo = daemon.home / "code" / "app"
        run_git(tmp_path, "clone", "-q", str(origin), str(repo))
        github = "https://github.com/acme/app.git"
        run_git(repo, "remote", "set-url", "origin", github)
        run_git(repo, "config", f"url.{origin}.insteadOf", github)
        project = await add_project(projects, daemon, repo)
        branch = await projects.create_branch(project["id"], "bump", title="提升版本")
        worktree = Path(branch["worktree_path"])
        with pytest.raises(ProjectError) as exc:
            await projects.open_pull_request(branch["id"])
        assert exc.value.code == "clean"
        (worktree / "app.py").write_text("v = 2\n")
        with pytest.raises(ProjectError) as exc:
            await projects.open_pull_request(branch["id"])
        assert exc.value.code == "dirty"
        commit_all(worktree, "bump")

        pr = await projects.open_pull_request(branch["id"])
        assert (pr["number"], pr["state"], pr["checks"]) == (7, "open", "running")
        assert pr["title"] == "提升版本"
        calls = log.read_text().splitlines()
        created = "pr create --head bump --base main --title 提升版本"
        assert any(c.startswith(created) for c in calls)
        assert run_git(origin, "branch", "--list", "bump").strip() == "bump"
        assert (await projects.get_branch(branch["id"]))["pr_id"] == f"{project['id']}#7"
        # Opening again returns the open one instead of a second PR.
        assert (await projects.open_pull_request(branch["id"]))["number"] == 7
        assert sum("pr create" in c for c in log.read_text().splitlines()) == 1

        status = await projects.branch_status(branch["id"])
        assert status["ahead"] == 1 and status["pr"]["number"] == 7 and status["github"] is True

        (tmp_path / "pr.json.refuse").write_text("")
        with pytest.raises(ProjectError) as exc:
            await projects.merge_branch(branch["id"])
        assert exc.value.code == "merge_refused"
        assert "policy prohibits" in exc.value.message
        assert worktree.exists() and (await projects.get_branch(branch["id"]))["name"] == "bump"

        (tmp_path / "pr.json.refuse").unlink()
        result = await projects.merge_branch(branch["id"])
        assert result["merged"] is True and result["pr_number"] == 7
        merges = [c for c in log.read_text().splitlines() if c.startswith("pr merge")]
        assert merges == ["pr merge 7 --squash", "pr merge 7 --squash"]
        assert (repo / "app.py").read_text() == "v = 2\n"
        assert not worktree.exists()

        # A new workspace with the same name does not inherit the merged PR.
        state.write_text(state.read_text().replace('"OPEN"', '"MERGED"'))
        again = await projects.create_branch(project["id"], "bump")
        assert (await projects.branch_status(again["id"]))["pr"] is None
        # Merging it opens a new PR rather than retrying the merged one.
        (Path(again["worktree_path"]) / "app.py").write_text("v = 3\n")
        commit_all(Path(again["worktree_path"]), "bump again")
        assert (await projects.merge_branch(again["id"]))["merged"] is True
        assert sum(c.startswith("pr create") for c in log.read_text().splitlines()) == 2
        assert (repo / "app.py").read_text() == "v = 3\n"
    finally:
        await daemon.stop()
        daemon.cleanup()


async def test_open_pr_needs_a_github_project(projects: Projects, daemon: DaemonHarness) -> None:
    repo = make_repo(daemon.home / "code" / "app")
    project = await add_project(projects, daemon, repo)
    branch = await projects.create_branch(project["id"], "bump")
    (Path(branch["worktree_path"]) / "app.py").write_text("x\n")
    commit_all(Path(branch["worktree_path"]), "x")
    with pytest.raises(ProjectError) as exc:
        await projects.open_pull_request(branch["id"])
    assert exc.value.code == "invalid"
