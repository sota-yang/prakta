"""Merging an owner-started worker's branch from the web, and the refusals
the merge button shows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from prakta_sdk import Ended
from tests.server.api.test_routes_conformance import git, until
from tests.spec.contract import assert_matches


async def test_merge_an_owner_started_branch_and_its_refusals(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    repo: Path = world["repo"]
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(repo)}
    )
    pid = project["id"]
    r = await http.post(
        "/api/sessions",
        json={
            "kind": "worker",
            "worker": "scripted",
            "project_id": pid,
            "prompt": "加个健康检查",
            "branch": {"mode": "new", "name": "health"},
        },
    )
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]
    merge = f"/api/projects/{pid}/branches/health/merge"

    # The worker still runs there: the merge would pull its worktree away.
    r = await http.post(merge, json={})
    assert r.status_code == 409, r.text
    error = r.json()["error"]
    assert error["code"] == "busy" and error["details"] == [
        {"session_id": session_id, "state": "running"}
    ]
    assert "还在 health 上干活" in error["message"]

    run = world["worker"].runs[-1]
    run.add(Ended(final_text="加好了"))
    run.close()
    await until(lambda: _ended(c, session_id), 10)
    worktree = Path((await c.projects.get_branch(f"{pid}/health"))["worktree_path"])

    (worktree / "health.py").write_text("ok = True\n")
    r = await http.post(merge, json={})
    assert r.status_code == 409, r.text
    error = r.json()["error"]
    assert error["code"] == "dirty" and error["details"] == [{"branch": ["health.py"]}]

    git(worktree, "add", "-A")
    git(worktree, "commit", "-q", "-m", "health check")
    (repo / "README.md").write_text("# demo, edited by the owner\n")
    r = await http.post(merge, json={})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["details"] == [{"main": ["README.md"]}]

    r = await http.post(merge, json={"strategy": "octopus"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid"

    git(repo, "checkout", "-q", "README.md")
    r = await http.post(merge, json={"strategy": "squash"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert_matches("mergeBranch", 200, body)
    assert body["merged"] is True and body["via"] == "local" and body["conflicts"] == []
    assert body["branch"]["name"] == "health" and body["deploy"] is None
    assert (repo / "health.py").read_text() == "ok = True\n"
    r = await http.post(merge, json={})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


async def _ended(c: Any, session_id: str) -> bool:
    return (await c.workers.get_session(session_id))["state"] == "done"


async def test_apply_merge_refuses_a_branch_that_moved_after_approval(
    world: dict[str, Any],
) -> None:
    """The approved head_sha is a pin: if the branch gains a commit after the
    owner approved, apply_merge must refuse instead of merging the new tip."""
    c = world["container"]
    repo: Path = world["repo"]
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(repo)}
    )
    pid = project["id"]
    r = await world["http"].post(
        "/api/sessions",
        json={
            "kind": "worker",
            "worker": "scripted",
            "project_id": pid,
            "prompt": "move guard",
            "branch": {"mode": "new", "name": "moved"},
        },
    )
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]
    run = world["worker"].runs[-1]
    run.add(Ended(final_text="done"))
    run.close()
    await until(lambda: _ended(c, session_id), 10)

    branch_id = f"{pid}/moved"
    approved_sha = (await c.projects.get_branch(branch_id))["head_sha"]
    worktree = Path((await c.projects.get_branch(branch_id))["worktree_path"])
    (worktree / "later.py").write_text("later = True\n")
    git(worktree, "add", "-A")
    git(worktree, "commit", "-q", "-m", "moved after approval")
    assert (await c.projects.sync_branch_facts(branch_id))["head_sha"] != approved_sha

    message = await c.workers.apply_merge(
        {
            "session_id": session_id,
            "branch_id": branch_id,
            "head_sha": approved_sha,
            "method": "squash",
        }
    )
    assert "后来又动了" in message
    # The branch is still there: nothing was merged/deleted.
    assert await c.projects.get_branch(branch_id)
