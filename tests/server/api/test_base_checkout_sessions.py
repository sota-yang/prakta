"""Session-scoped diff/file resolution for branch_id-NULL base-checkout runs.

A read-only in-place worker has no branches row; its ``/api/sessions/{id}/diff``
must resolve the synthetic default-branch checkout instead of 404ing.
"""

from __future__ import annotations

import os
import subprocess
from typing import Any


def _git(cwd: Any, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True)


async def test_in_place_session_diff_resolves_base_checkout(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    repo = world["repo"]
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
            "prompt": "只读看看",
            "branch": {"mode": "existing", "name": project["default_branch"]},
            "read_only": True,
            "in_place": True,
        },
    )
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]
    assert r.json()["branch_id"] is None

    diff = await http.get(f"/api/sessions/{session_id}/diff")
    assert diff.status_code == 200, diff.text
    body = diff.json()
    assert body["base"] == project["default_branch"]
    assert "files" in body

    file_resp = await http.get(f"/api/sessions/{session_id}/files/README.md")
    assert file_resp.status_code == 200, file_resp.text
    assert "content" in file_resp.json()


async def test_in_place_worker_uses_live_branch_when_checkout_drifts(
    world: dict[str, Any],
) -> None:
    http = world["http"]
    c = world["container"]
    repo = world["repo"]
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(repo)}
    )
    pid = project["id"]
    assert project["default_branch"] == "main"

    # The owner manually checks out a feature branch in the main checkout.
    _git(repo, "checkout", "-q", "-b", "feature-x")

    r = await http.post(
        "/api/sessions",
        json={
            "kind": "worker",
            "worker": "scripted",
            "project_id": pid,
            "prompt": "只读看看",
            "branch": {"mode": "existing", "name": "feature-x"},
            "read_only": True,
            "in_place": True,
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["id"]
    assert body["branch_id"] is None
    # Identity follows the live checkout, not the stored canonical default.
    assert body["branch"] == "feature-x"

    tree = (await http.get("/api/tree")).json()
    proj = next(p for p in tree["projects"] if p["project"]["id"] == pid)
    base = next(b for b in proj["branches"] if b.get("main_checkout"))
    assert base["id"] == f"{pid}/@base"
    assert base["name"] == "@base"
    assert base["live_branch"] == "feature-x"
    assert {s["id"] for s in base["sessions"]} >= {sid}
    # No phantom main row was synthesized for the drifted stored default.
    assert all(b["name"] != "main" or not b.get("main_checkout") for b in proj["branches"])


async def test_stale_labeled_base_session_diff_still_resolves_by_cwd(
    world: dict[str, Any],
) -> None:
    http = world["http"]
    c = world["container"]
    repo = world["repo"]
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
            "prompt": "只读冒烟",
            "branch": {"mode": "existing", "name": "main"},
            "read_only": True,
            "in_place": True,
        },
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]

    # Simulate a default-branch correction / checkout switch that leaves the
    # historical session carrying a label no longer accepted by _base_branch.
    await c.db.execute(
        "UPDATE prakta.worker_sessions SET branch = 'feat/old-name' WHERE id = %s", (sid,)
    )

    diff = await http.get(f"/api/sessions/{sid}/diff")
    assert diff.status_code == 200, diff.text
    assert diff.json()["base"] == "main"
    file_resp = await http.get(f"/api/sessions/{sid}/files/README.md")
    assert file_resp.status_code == 200, file_resp.text
