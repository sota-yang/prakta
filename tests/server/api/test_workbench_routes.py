"""Rename, status and commit of a branch workspace over HTTP, against the contract."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from prakta_sdk import Ended
from tests.server.api.test_routes_conformance import until
from tests.spec.contract import assert_matches


async def test_rename_status_and_commit_a_workspace(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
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
    base = f"/api/projects/{pid}/branches/health"

    tree = (await http.get("/api/tree")).json()
    row = next(b for p in tree["projects"] for b in p["branches"] if b["name"] == "health")
    assert row["title"] == "加个健康检查"

    r = await http.patch(base, json={"title": "健康检查"})
    assert r.status_code == 200, r.text
    assert_matches("updateBranch", 200, r.json())
    assert r.json()["title"] == "健康检查" and r.json()["name"] == "health"
    r = await http.patch(f"/api/projects/{pid}/branches/@base", json={"title": "x"})
    assert r.status_code == 422

    worktree = Path((await c.projects.get_branch(f"{pid}/health"))["worktree_path"])
    (worktree / "health.py").write_text("ok = True\n")
    r = await http.get(f"{base}/status")
    assert r.status_code == 200, r.text
    status = r.json()
    assert_matches("getBranchStatus", 200, status)
    assert status["busy"] is True and status["busy_session_id"] == session_id
    assert status["dirty_count"] == 1 and status["title"] == "健康检查"
    assert status["path"] == str(worktree)

    r = await http.post(f"{base}/commit", json={"message": "health check"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "busy"

    run = world["worker"].runs[-1]
    run.add(Ended(final_text="加好了"))
    run.close()
    await until(lambda: _ended(c, session_id), 10)

    r = await http.post(f"{base}/commit", json={"message": "health check"})
    assert r.status_code == 200, r.text
    assert_matches("commitBranch", 200, r.json())
    assert r.json()["files"] == 1 and r.json()["branch"]["ahead"] == 1
    r = await http.post(f"{base}/commit", json={"message": "again"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "clean"

    # The demo repo has no GitHub origin.
    r = await http.post(f"{base}/pr", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid"


async def _ended(c: Any, session_id: str) -> bool:
    return (await c.workers.get_session(session_id))["state"] == "done"
