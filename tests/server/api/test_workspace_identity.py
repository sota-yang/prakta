"""Stable workspace identity, detached incarnations and older-run paging."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from prakta_sdk import Ended
from tests.server.api.test_routes_conformance import git, until


async def _project(world: dict[str, Any]) -> str:
    project = await world["container"].projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    )
    return str(project["id"])


async def _start(
    http: Any,
    pid: str,
    name: str,
    *,
    mode: str = "existing",
    read_only: bool = False,
    base: str | None = None,
) -> dict[str, Any]:
    branch: dict[str, Any] = {"mode": mode, "name": name}
    body: dict[str, Any] = {
        "kind": "worker",
        "worker": "scripted",
        "project_id": pid,
        "prompt": "workspace lifecycle",
        "branch": branch,
        "read_only": read_only,
    }
    if base is not None:
        body["base"] = base
    response = await http.post("/api/sessions", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def _end(world: dict[str, Any], session_id: str, run_index: int) -> None:
    run = world["worker"].runs[run_index]
    run.add(Ended(final_text="done"))
    run.close()
    await until(
        lambda: _state_done(world["container"], session_id),
        10,
    )


async def _state_done(container: Any, session_id: str) -> Any:
    return (await container.workers.get_session(session_id))["state"] == "done"


def _branch_url(pid: str, name: str, suffix: str = "") -> str:
    return f"/api/projects/{pid}/branches/{quote(name, safe='')}{suffix}"


async def test_base_identity_survives_checkout_switch_and_old_live_link_fails(
    world: dict[str, Any],
) -> None:
    http = world["http"]
    repo: Path = world["repo"]
    pid = await _project(world)
    git(repo, "checkout", "-q", "-b", "feature-x")
    session = await _start(http, pid, "@base", read_only=True)
    assert session["branch_id"] is None
    assert session["can_continue"] is True
    await _end(world, session["id"], 0)

    git(repo, "checkout", "-q", "-b", "feature-y")

    current = await http.get(_branch_url(pid, "@base", "/files/README.md"))
    assert current.status_code == 200, current.text
    legacy = await http.get(_branch_url(pid, "main", "/files/README.md"))
    assert legacy.status_code == 200, legacy.text
    stale = await http.get(_branch_url(pid, "feature-x", "/files/README.md"))
    assert stale.status_code == 404, stale.text

    history = await http.get(f"/api/sessions/{session['id']}/diff")
    assert history.status_code == 200, history.text

    tree = (await http.get("/api/tree")).json()
    project = next(p for p in tree["projects"] if p["project"]["id"] == pid)
    base = next(b for b in project["branches"] if b.get("main_checkout"))
    assert base["id"] == f"{pid}/@base"
    assert base["name"] == "@base"
    assert base["live_branch"] == "feature-y"
    assert any(s["id"] == session["id"] for s in base["sessions"])


async def test_deleted_incarnation_never_rebinds_to_same_name(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    pid = await _project(world)
    session = await _start(http, pid, "gone", mode="new")
    sid = session["id"]
    branch_id = session["branch_id"]
    assert branch_id == f"{pid}/gone"
    await _end(world, sid, 0)

    deleted = await http.delete(_branch_url(pid, "gone"))
    assert deleted.status_code == 204, deleted.text

    historical = (await http.get(f"/api/sessions/{sid}")).json()
    assert historical["workspace_gone"] is True
    assert historical["can_continue"] is False
    assert historical["can_merge"] is False
    events = await http.get(f"/api/sessions/{sid}/entries")
    assert events.status_code == 200, events.text
    for suffix in ("/diff", "/files/README.md"):
        blocked = await http.get(f"/api/sessions/{sid}{suffix}")
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error"]["code"] == "workspace_gone"
    merge = await http.post(_branch_url(pid, "gone", "/merge"), json={"session_id": sid})
    assert merge.status_code == 409, merge.text
    assert merge.json()["error"]["code"] == "workspace_gone"

    recreated = await http.post(
        f"/api/projects/{pid}/branches", json={"name": "gone", "base": "main"}
    )
    assert recreated.status_code == 201, recreated.text
    assert (await c.projects.get_branch(f"{pid}/gone"))["id"] == branch_id
    still_gone = (await http.get(f"/api/sessions/{sid}")).json()
    assert still_gone["workspace_gone"] is True
    blocked = await http.get(f"/api/sessions/{sid}/diff")
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "workspace_gone"

    current_page = await http.get(_branch_url(pid, "gone", "/sessions"))
    assert current_page.status_code == 200, current_page.text
    assert current_page.json()["total"] == 0
    detached_page = await http.get(_branch_url(pid, "@gone/gone", "/sessions"))
    assert detached_page.status_code == 200, detached_page.text
    assert [s["id"] for s in detached_page.json()["items"]] == [sid]


async def test_create_and_merge_use_actual_at_base_target(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    repo: Path = world["repo"]
    pid = await _project(world)
    git(repo, "checkout", "-q", "-b", "selected")
    await c.db.execute(
        "UPDATE prakta.projects SET default_branch = 'canonical-stale' WHERE id = %s",
        (pid,),
    )

    session = await _start(http, pid, "child", mode="new", base="@base")
    assert session["base"] == "selected"
    branch = (await http.get(f"/api/projects/{pid}")).json()
    child = next(b for b in branch["branches"] if b["name"] == "child")
    assert child["base"] == "selected"
    await _end(world, session["id"], 0)

    merge = await http.post(_branch_url(pid, "child", "/merge"), json={"session_id": session["id"]})
    assert merge.status_code == 200, merge.text
    result = merge.json()
    assert result["merged"] is True
    assert result["base"] == "selected"


async def test_branch_and_project_delete_share_busy_guard(world: dict[str, Any]) -> None:
    http = world["http"]
    pid = await _project(world)
    session = await _start(http, pid, "busy", mode="new")
    assert (await http.get(f"/api/sessions/{session['id']}")).json()["can_merge"] is False

    branch = await http.delete(_branch_url(pid, "busy"))
    assert branch.status_code == 409, branch.text
    assert branch.json()["error"]["code"] == "busy"
    assert branch.json()["error"]["details"][0]["session_id"] == session["id"]

    project = await http.delete(f"/api/projects/{pid}")
    assert project.status_code == 409, project.text
    assert project.json()["error"]["code"] == "busy"

    await _end(world, session["id"], 0)
    deleted = await http.delete(f"/api/projects/{pid}")
    assert deleted.status_code == 204, deleted.text
    missing = await http.get(f"/api/projects/{pid}")
    assert missing.status_code == 404
    historical = (await http.get(f"/api/sessions/{session['id']}")).json()
    assert historical["workspace_gone"] is True
    tree = (await http.get("/api/tree")).json()
    gone = next(
        b
        for p in tree["projects"]
        if p["project"]["id"] == pid
        for b in p["branches"]
        if b.get("workspace_gone")
    )
    assert gone["id"] == f"{pid}/@gone/busy"
    assert gone["can_merge"] is False and gone["session_count"] == 1


async def test_workspace_sessions_have_cursor_beyond_tree_cap(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    pid = await _project(world)
    branch = await c.projects.create_branch(pid, "many", base="main")
    async with c.db.transaction() as conn:
        await conn.execute(
            """
            INSERT INTO prakta.worker_sessions
                (id, run_id, worker, project_id, branch_id, branch, cwd, state,
                 started_at, last_activity_at)
            SELECT 'w-old-' || g, 'w-old-' || g, 'scripted', %s, %s, 'many', %s,
                   'done', now() - make_interval(mins => g), now() - make_interval(mins => g)
            FROM generate_series(1, 35) AS g
            """,
            (pid, branch["id"], branch["worktree_path"]),
        )

    tree = (await http.get("/api/tree")).json()
    project = next(p for p in tree["projects"] if p["project"]["id"] == pid)
    row = next(b for b in project["branches"] if b["id"] == branch["id"])
    assert len(row["sessions"]) == 30
    assert row["session_count"] == 35
    assert row["older_sessions_count"] == 5
    assert row["has_more_sessions"] is True
    assert row["sessions_next_cursor"] == "30"

    first = await http.get(_branch_url(pid, "many", "/sessions?limit=30"))
    assert first.status_code == 200, first.text
    page = first.json()
    assert len(page["items"]) == 30 and page["total"] == 35
    assert page["next_cursor"] == "30"

    second = await http.get(_branch_url(pid, "many", "/sessions?limit=30&cursor=30"))
    assert second.status_code == 200, second.text
    older = second.json()
    assert len(older["items"]) == 5 and older["next_cursor"] is None
    assert {s["id"] for s in older["items"]}.isdisjoint({s["id"] for s in page["items"]})
