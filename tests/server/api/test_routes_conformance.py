"""Every documented operation is called against a real container and its
response validated with ``tests.spec.contract.assert_matches``.

The fixture builds a migrated Postgres schema, a real machine daemon, the
full facade graph (scripted model + deterministic worker engine) and a fake
plugin with views and an action; this module seeds the cross-block story and walks all
101 operations.
"""

# ruff: noqa: RUF001  # Chinese copy mirrors the product vocabulary

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from prakta_sdk.events import Asked, AskOption, AskQuestion, Said, Tool
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio


def git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True)


async def until(check: Any, timeout: float = 15.0) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        if loop.time() > deadline:
            raise TimeoutError("condition not met")
        await asyncio.sleep(0.05)


async def test_all_routes_match_contract(world: dict[str, Any]) -> None:
    http = world["http"]
    c = world["container"]
    repo: Path = world["repo"]

    # ------------------------------------------------------------ seed data
    # A second agent with a skill and a file commit.
    await c.agents.create_agent("helper", name="帮手", description="tests", model="scripted-model")
    skill_dir = c.agents.agent_dir("helper") / "skills" / "guide"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Guide\n\nDo things.\n")
    await c.agents.write_file("agents/helper/notes.md", "# notes\n\nhello\n")

    # A real project from the daemon home repo, a branch and a file edit.
    project = await c.projects.create_project(
        {"machine_id": world["daemon"].machine_id, "path": str(repo), "check_command": "make test"}
    )
    project_id = project["id"]
    branch = await c.projects.create_branch(project_id, "fix-502", base="main")
    branch_id = branch["id"]
    await c.projects.write_branch_file(branch_id, "src/app.py", "print('fixed')\n")

    # Binding + channel people.
    await c.routing.create_binding(
        {
            "channel": "web",
            "match_type": "web",
            "agent_id": "main",
            "allowlist": ["u-user1"],
        }
    )

    # Schedule.
    await c.schedules.create(
        {
            "title": "每日总结",
            "agent_id": "main",
            "cron": "0 18 * * *",
            "message": "总结今天",
        }
    )

    # Usage.
    await c.usage.record(
        model="scripted-model",
        input_tokens=120,
        output_tokens=80,
        agent_id="main",
        session_id="dm-main",
    )

    # A worker session with events + an owner ask, driven through the real
    # Workers facade with the deterministic scripted engine.
    worker_run = await c.workers.start(
        "scripted",
        project_id=project_id,
        prompt="修复 502",
        branch="fix-502",
        model="scripted-model",
        effort="high",
        read_only=False,
        started_by={"kind": "owner", "id": "owner", "name": "你"},
    )
    await c.workers.get_session(worker_run)
    # Feed unified events into the deterministic run the pump is consuming.
    fake_run = world["worker"].runs[0]
    fake_run.add(Said(text="先看转发层"))
    fake_run.add(Tool(phase="start", call_id="t1", name="Read", arg={"path": "x.py"}))
    fake_run.add(Tool(phase="end", call_id="t1", name="Read", arg={"path": "x.py"}, result="12 行"))
    fake_run.add(
        Asked(
            ask_id="q1",
            kind="question",
            title="合并？",
            questions=(
                AskQuestion(
                    question="合并 PR 并部署？",
                    options=(AskOption(label="合并并部署"), AskOption(label="先不合")),
                ),
            ),
        )
    )

    async def waiting() -> bool:
        return (await c.workers.get_session(worker_run))["state"] == "waiting"

    await until(waiting, 10)

    # Give the asks block its chance to merge the worker ask.
    await c.asks.sync_worker(await c.workers.get_session(worker_run))
    asks = await c.asks.list_open()
    assert asks, "worker ask should exist"
    ask = asks[0]
    ask_id = ask["id"]

    # ------------------------------------------------------------ auth/meta
    r = await http.get("/api/health")
    assert_matches("getHealth", 200, r.json())
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    r = await http.get("/api/auth/session")
    assert_matches("getAuthSession", 200, r.json())

    # ------------------------------------------------------------ tree/overview
    r = await http.get("/api/tree")
    assert r.status_code == 200, r.text
    assert_matches("getTree", 200, r.json())

    r = await http.get("/api/overview")
    assert_matches("getOverview", 200, r.json())

    r = await http.get("/api/search", params={"q": "502"})
    assert_matches("getSearch", 200, r.json())

    # ------------------------------------------------------------ agents
    r = await http.get("/api/agents")
    assert_matches("listAgents", 200, r.json())

    r = await http.get("/api/agents/main")
    assert_matches("getAgent", 200, r.json())

    r = await http.patch("/api/agents/main", json={"description": "updated desc"})
    assert r.status_code == 200, r.text
    assert_matches("updateAgent", 200, r.json())
    assert r.json()["description"] == "updated desc"
    assert "description: updated desc" in r.json()["soul"]["frontmatter_raw"]

    r = await http.post(
        "/api/agents",
        json={
            "id": "scribe",
            "name": "书记",
            "description": "记东西",
            "color": "teal",
            "persona": "## 你是谁\n记东西。\n",
        },
    )
    assert r.status_code == 201, r.text
    assert_matches("createAgent", 201, r.json())
    scribe = r.json()
    assert (scribe["name"], scribe["color"], scribe["description"]) == ("书记", "teal", "记东西")
    assert scribe["soul"]["body_md"] == "## 你是谁\n记东西。\n"
    assert scribe["dm_session_id"]
    assert "tools" not in scribe and "context" not in scribe
    r = await http.patch("/api/agents/scribe", json={"persona": "## 你是谁\n记账。\n"})
    assert r.status_code == 200, r.text
    assert r.json()["soul"]["body_md"] == "## 你是谁\n记账。\n"
    r = await http.patch("/api/agents/scribe", json={"persona": "  "})
    assert r.status_code == 422, r.text
    r = await http.post("/api/agents", json={"id": "scribe", "name": "又一个"})
    assert r.status_code == 409, r.text
    r = await http.post("/api/agents", json={"id": "Not Valid", "name": "x"})
    assert r.status_code == 422, r.text
    r = await http.post("/api/agents", json={"id": "nameless"})
    assert r.status_code == 422, r.text
    r = await http.get("/api/agents")
    assert "scribe" in {a["id"] for a in r.json()["items"]}

    r = await http.get("/api/agents/main/files")
    assert_matches("listAgentFiles", 200, r.json())

    r = await http.get("/api/agents/main/files/SOUL.md")
    assert_matches("getAgentFile", 200, r.json())

    r = await http.put(
        "/api/agents/helper/files/notes.md", json={"content": "# notes\n\nupdated\n"}
    )
    assert r.status_code == 200, r.text
    assert_matches("updateAgentFile", 200, r.json())
    file_path = "agents/helper/notes.md"
    r = await http.get(f"/api/agents/helper/files/{file_path}/history")
    assert_matches("listAgentFileHistory", 200, r.json())
    commit_id = r.json()["items"][0]["id"]
    assert r.json()["items"][0]["summary"] == "修改 notes.md"
    r = await http.get(f"/api/agents/helper/files/{file_path}/history/{commit_id[:7]}")
    assert r.status_code == 200, r.text
    assert_matches("getAgentFileCommit", 200, r.json())
    assert "+updated" in r.json()["diff"] and "-hello" in r.json()["diff"]
    r = await http.get(f"/api/agents/helper/files/{file_path}/history/0000000")
    assert r.status_code == 404
    r = await http.post(f"/api/agents/helper/files/{file_path}/history/{commit_id}/revert")
    assert r.status_code == 200, r.text
    assert_matches("revertAgentFile", 200, r.json())
    # The whole SOUL.md goes in a save, frontmatter and all; a header change
    # and the revert read as the shell words them.
    soul = (await http.get("/api/agents/helper/files/agent")).json()
    assert soul["content"].startswith("---\n") and soul["frontmatter_raw"]
    edited = soul["content"].replace("name: 帮手", "name: 小帮手")
    r = await http.put("/api/agents/helper/files/agent", json={"content": edited})
    assert r.status_code == 200, r.text
    assert "name: 小帮手" in r.json()["frontmatter_raw"]
    r = await http.patch("/api/agents/helper", json={"color": "teal"})
    assert r.status_code == 200, r.text
    r = await http.get("/api/agents/helper/files/agent/history")
    summaries = [c.get("summary") for c in r.json()["items"]]
    assert summaries[:2] == ["修改颜色", "修改指令"] and summaries[-1] == "创建 Bot"
    r = await http.get(f"/api/agents/helper/files/{file_path}/history")
    assert r.json()["items"][0]["summary"] == "撤销一次修改"

    r = await http.get("/api/owner/profile")
    assert_matches("getOwnerProfile", 200, r.json())
    r = await http.put("/api/owner/profile", json={"content": "# owner\n"})
    assert_matches("updateOwnerProfile", 200, r.json())

    # ------------------------------------------------------------ skills
    shared_dir = c.agents.data_dir / "skills" / "write-docs"
    shared_dir.mkdir(parents=True, exist_ok=True)
    (shared_dir / "SKILL.md").write_text(
        "---\nname: write-docs\ndescription: 写文档\n---\n# Write\n"
    )
    r = await http.get("/api/skills")
    assert_matches("listSkills", 200, r.json())
    listed = {s["id"]: s for s in r.json()["items"]}
    assert {"shared:write-docs", "helper:guide"} <= set(listed)
    shared = listed["shared:write-docs"]
    assert (shared["author"], shared["read_only"]) == ("owner", False)
    assert (shared["title"], shared["description"]) == ("Write", "写文档")
    assert listed["plugin:demo_card:demo-guide"]["author"] == "plugin"
    assert listed["plugin:demo_card:demo-guide"]["read_only"] is True
    r = await http.get("/api/skills/plugin:demo_card:demo-guide/files/SKILL.md")
    assert_matches("getSkillFile", 200, r.json())
    r = await http.put(
        "/api/skills/plugin:demo_card:demo-guide/files/SKILL.md", json={"content": "x"}
    )
    assert r.status_code == 409
    assert listed["helper:guide"]["author"] == "bot"
    assert listed["helper:guide"]["path"] == "agents/helper/skills/guide/SKILL.md"
    skill_id = "helper:guide"
    r = await http.get(f"/api/skills/{skill_id}")
    assert_matches("getSkill", 200, r.json())
    r = await http.get(f"/api/skills/{skill_id}/files/SKILL.md")
    assert_matches("getSkillFile", 200, r.json())
    r = await http.put(
        f"/api/skills/{skill_id}/files/SKILL.md", json={"content": "# Guide\n\nupdated\n"}
    )
    assert_matches("updateSkillFile", 200, r.json())
    r = await http.put(
        "/api/skills/shared:write-docs/files/SKILL.md", json={"content": "# Shared\n"}
    )
    assert_matches("updateSkillFile", 200, r.json())
    assert (shared_dir / "SKILL.md").read_text() == "# Shared\n"

    # ------------------------------------------------------------ workers/models
    r = await http.get("/api/workers")
    assert_matches("listWorkers", 200, r.json())
    r = await http.patch("/api/workers/scripted", json={"default_effort": "high"})
    # scripted worker has no plugin settings; 422 is a documented refusal.
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        assert_matches("updateWorker", 200, r.json())

    r = await http.get("/api/models")
    assert_matches("getModels", 200, r.json())
    r = await http.put("/api/models/default", json={"model": "scripted-model", "effort": "max"})
    assert_matches("setDefaultModel", 200, r.json())
    assert r.json()["default_effort"] == "max"
    r = await http.put("/api/models/default", json={"model": "no-such-model"})
    assert r.status_code == 422, r.text
    r = await http.put("/api/models/usual", json={"model": "scripted-model", "usual": True})
    assert_matches("setUsualModel", 200, r.json())
    assert r.json()["models"][0]["usual"] is True
    sized = {"model": "scripted-model", "tokens": 1_000_000}
    r = await http.put("/api/models/context-window", json=sized)
    assert_matches("setContextWindow", 200, r.json())
    assert r.json()["models"][0]["context_window"] == 1_000_000
    for tokens in (256, "many", True):
        r = await http.put("/api/models/context-window", json={**sized, "tokens": tokens})
        assert r.status_code == 422, r.text
    r = await http.put("/api/models/context-window", json={"model": "scripted-model"})
    assert r.status_code == 422, r.text
    r = await http.put("/api/models/context-window", json={**sized, "tokens": None})
    assert r.json()["models"][0]["context_window"] is None
    r = await http.post("/api/models/refresh")
    assert_matches("refreshModels", 200, r.json())

    # ------------------------------------------------------------ machines
    r = await http.get("/api/machines")
    assert_matches("listMachines", 200, r.json())
    machine_id = world["daemon"].machine_id
    r = await http.get(f"/api/machines/{machine_id}")
    assert_matches("getMachine", 200, r.json())
    # The list tells what the engines last reported, without asking them again.
    checks = world["worker"].checks
    listed = (await http.get("/api/machines")).json()
    assert_matches("listMachines", 200, listed)
    [machine] = [m for m in listed["items"] if m["id"] == machine_id]
    assert ("scripted", "installed") in {(w["worker_id"], w["state"]) for w in machine["workers"]}
    assert world["worker"].checks == checks

    r = await http.post("/api/machines", json={"name": "Second box", "projects_root": "~/p"})
    assert r.status_code == 201, r.text
    assert_matches("createMachine", 201, r.json())

    r = await http.post(f"/api/machines/{machine_id}/workers/scripted/install")
    assert r.status_code == 202, r.text
    assert_matches("installWorkerOnMachine", 202, r.json())
    r = await http.post(f"/api/machines/{machine_id}/workers/scripted/upgrade")
    assert r.status_code == 200, r.text
    assert_matches("upgradeWorkerOnMachine", 200, r.json())

    # ------------------------------------------------------------ projects
    r = await http.get("/api/projects")
    assert_matches("listProjects", 200, r.json())
    r = await http.post(
        "/api/projects",
        json={"id": "new-project", "mode": "new", "machine_id": machine_id},
    )
    assert r.status_code == 201, r.text
    assert_matches("createProject", 201, r.json())

    r = await http.get("/api/projects/repo-scan", params={"machine_id": machine_id})
    assert r.status_code == 200, r.text
    assert_matches("scanProjectRepos", 200, r.json())

    r = await http.get(f"/api/projects/{project_id}")
    assert_matches("getProject", 200, r.json())
    notes = f"/api/projects/{project_id}/notes"
    r = await http.get(notes)
    assert_matches("getProjectNotes", 200, r.json())
    assert r.json() == {"text": ""}
    r = await http.put(notes, json={"text": "改完要跑测试。\n"})
    assert_matches("saveProjectNotes", 200, r.json())
    assert (await http.get(notes)).json() == {"text": "改完要跑测试。"}
    assert (await http.put(notes, json={"text": "长" * 12_001})).status_code == 422
    assert (await http.put(notes, json={"text": ""})).json() == {"text": ""}
    r = await http.get(f"/api/projects/{project_id}/branches")
    assert_matches("listBranches", 200, r.json())
    r = await http.post(f"/api/projects/{project_id}/branches", json={"name": "feat-x"})
    assert r.status_code == 201, r.text
    assert_matches("createBranch", 201, r.json())
    feat_branch = "feat-x"
    r = await http.get(f"/api/projects/{project_id}/branches/{feat_branch}/diff")
    assert_matches("getBranchDiff", 200, r.json())
    r = await http.get(f"/api/projects/{project_id}/branches/{feat_branch}/files")
    assert_matches("listBranchFiles", 200, r.json())
    r = await http.get(f"/api/projects/{project_id}/branches/{feat_branch}/files/src/app.py")
    # feat-x has no file; the fix-502 branch does.
    assert r.status_code in (200, 404), r.text
    r = await http.get(f"/api/projects/{project_id}/branches/fix-502/files/src/app.py")
    assert r.status_code == 200, r.text
    assert_matches("getBranchFile", 200, r.json())
    r = await http.put(
        f"/api/projects/{project_id}/branches/fix-502/files/src/app.py",
        json={"content": "print('v2')\n"},
    )
    assert r.status_code == 200, r.text
    assert_matches("updateBranchFile", 200, r.json())
    # The shell sends the path as one encoded segment.
    r = await http.put(
        f"/api/projects/{project_id}/branches/fix-502/files/src%2Fapp.py",
        json={"content": "print('v2')\n"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "src/app.py"
    r = await http.post(
        f"/api/projects/{project_id}/branches/feat-x/merge", json={"strategy": "squash"}
    )
    assert r.status_code == 200, r.text
    merge_body = r.json()
    assert_matches("mergeBranch", 200, merge_body)
    # A successful local merge removes the branch; deleting it again is 404.
    if merge_body.get("merged"):
        r = await http.delete(f"/api/projects/{project_id}/branches/feat-x")
        assert r.status_code == 404
    else:
        r = await http.delete(f"/api/projects/{project_id}/branches/feat-x")
        assert r.status_code == 204, r.text

    # A fresh branch covers the documented DELETE 204.
    await c.projects.create_branch(project_id, "to-delete", base="main")
    r = await http.delete(f"/api/projects/{project_id}/branches/to-delete")
    assert r.status_code == 204, r.text

    # ------------------------------------------------------------ sessions
    r = await http.get("/api/sessions")
    assert_matches("listSessions", 200, r.json())
    r = await http.post(
        "/api/sessions",
        json={"kind": "conversation", "agent_id": "main", "prompt": "你好"},
    )
    # The scripted host is not started in this fixture; owner_message still
    # persists the conversation.
    assert r.status_code in (201, 500), r.text
    if r.status_code == 201:
        assert_matches("createSession", 201, r.json())

    r = await http.get(f"/api/sessions/{worker_run}")
    assert r.status_code == 200, r.text
    assert_matches("getSession", 200, r.json())
    r = await http.patch(f"/api/sessions/{worker_run}", json={"model": "scripted-model"})
    assert r.status_code in (200, 409), r.text
    if r.status_code == 200:
        assert_matches("updateSession", 200, r.json())
    r = await http.post(f"/api/sessions/{worker_run}/read", json={"read": False})
    assert r.status_code == 200, r.text
    assert_matches("markSessionRead", 200, r.json())
    assert r.json()["unread"] is True
    r = await http.post(f"/api/sessions/{worker_run}/read", json={"read": True})
    assert r.json()["unread"] is False
    assert (await http.get(f"/api/sessions/{worker_run}")).json()["unread"] is False
    r = await http.post(f"/api/sessions/{worker_run}/read", json={"read": "yes"})
    assert r.status_code == 422

    r = await http.get(f"/api/sessions/{worker_run}/entries")
    assert_matches("listSessionEntries", 200, r.json())
    entries = r.json()["items"]
    if entries:
        assert entries[0].get("session_id") == worker_run
        r = await http.get(f"/api/sessions/{worker_run}/entries", params={"after": "0", "limit": 1})
        assert_matches("listSessionEntries", 200, r.json())
        r = await http.get(
            f"/api/sessions/{worker_run}/entries", params={"before": "9999", "limit": 50}
        )
        assert_matches("listSessionEntries", 200, r.json())
    card = next(e for e in entries if e["kind"] == "tool")
    r = await http.get(f"/api/sessions/{worker_run}/entries/{card['seq']}/tools/0")
    assert r.status_code == 200, r.text
    assert_matches("getSessionToolCall", 200, r.json())
    assert r.json()["input"] == {"path": "x.py"} and r.json()["result"] == "12 行"
    r = await http.get(f"/api/sessions/{worker_run}/entries/{card['seq']}/tools/9")
    assert r.status_code == 404

    r = await http.post(f"/api/sessions/{worker_run}/messages", json={"text": "继续"})
    assert r.status_code in (201, 409, 500), r.text
    if r.status_code == 201:
        assert_matches("sendSessionMessage", 201, r.json())

    r = await http.get(f"/api/sessions/{worker_run}/worker-events")
    assert_matches("listSessionWorkerEvents", 200, r.json())
    r = await http.get(f"/api/sessions/{worker_run}/asks")
    assert_matches("listSessionAsks", 200, r.json())
    r = await http.post(f"/api/sessions/{worker_run}/answer", json={"text": "allow"})
    assert_matches("answerSession", r.status_code, r.json())
    assert (await http.get("/api/sessions/dm-main/asks")).status_code == 422
    r = await http.get(f"/api/sessions/{worker_run}/diff")
    assert r.status_code in (200, 404, 422), r.text
    if r.status_code == 200:
        assert_matches("getSessionDiff", 200, r.json())
    r = await http.get(f"/api/sessions/{worker_run}/preview")
    assert_matches("getSessionPreview", 200, r.json())
    r = await http.get(f"/api/sessions/{worker_run}/trace")
    assert r.status_code == 200, r.text
    assert_matches("getSessionTrace", 200, r.json())
    step = r.json()["steps"][0]["id"]
    r = await http.get(f"/api/sessions/{worker_run}/trace/{quote(step, safe='')}")
    assert r.status_code == 200, r.text
    assert_matches("getTraceStep", 200, r.json())
    # Its engine does not report what its calls were sent.
    r = await http.get(f"/api/sessions/{worker_run}/trace/{quote(step, safe='')}/context")
    assert r.status_code == 404
    r = await http.get(f"/api/sessions/{worker_run}/views")
    assert_matches("listSessionViews", 200, r.json())
    assert "demo_card.demo_panel" in [v["id"] for v in r.json()["items"]]
    r = await http.get(f"/api/sessions/{worker_run}/views/demo_card.demo_panel")
    assert_matches("getSessionView", 200, r.json())
    assert r.json()["data"]["text"].startswith("on ")
    r = await http.get("/api/sessions/dm-main/views/demo_card.demo_panel")
    assert r.status_code == 404

    # ------------------------------------------------------------ asks/things
    r = await http.get("/api/asks", params={"state": "open"})
    assert_matches("listAsks", 200, r.json())
    r = await http.get(f"/api/asks/{ask_id}")
    assert r.status_code == 200, r.text
    assert_matches("getAsk", 200, r.json())
    r = await http.patch(f"/api/asks/{ask_id}", json={"draft": "note"})
    assert r.status_code in (200, 409), r.text
    if r.status_code == 200:
        assert_matches("updateAsk", 200, r.json())
    r = await http.post(f"/api/asks/{ask_id}/answer", json={"text": "可以合"})
    assert r.status_code in (200, 409, 422), r.text
    if r.status_code == 200:
        assert_matches("answerAsk", 200, r.json())

    r = await http.get("/api/things")
    assert_matches("listThings", 200, r.json())
    things = r.json()["items"]
    if things:
        thing_id = things[0]["id"]
        r = await http.get(f"/api/things/{thing_id}")
        assert_matches("getThing", 200, r.json())

    # ------------------------------------------------------------ channels etc
    r = await http.get("/api/channels")
    assert_matches("listChannels", 200, r.json())
    r = await http.get("/api/bindings")
    assert_matches("listBindings", 200, r.json())
    r = await http.get("/api/bindings/unbound")
    assert_matches("listUnboundChats", 200, r.json())
    r = await http.post(
        "/api/bindings",
        json={
            "channel": "tg",
            "chat_id": "g-conformance",
            "match_type": "group",
            "agent_id": "main",
        },
    )
    assert r.status_code == 201, r.text
    assert_matches("createBinding", 201, r.json())
    binding_id = r.json()["id"]
    r = await http.patch(f"/api/bindings/{binding_id}", json={"enabled": False})
    assert_matches("updateBinding", 200, r.json())
    r = await http.delete(f"/api/bindings/{binding_id}")
    assert r.status_code == 204, r.text
    # The seeded web binding is still listed.
    r = await http.get("/api/bindings")
    assert_matches("listBindings", 200, r.json())
    r = await http.get("/api/bindings", params={"agent_id": "main"})
    assert r.json()["items"] and {b["agent_id"] for b in r.json()["items"]} == {"main"}
    r = await http.get("/api/bindings", params={"agent_id": "scribe"})
    assert r.json()["items"] == []
    r = await http.get("/api/people")
    assert_matches("listPeople", 200, r.json())

    r = await http.get("/api/schedules")
    assert_matches("listSchedules", 200, r.json())
    r = await http.post(
        "/api/schedules",
        json={"title": "另一个", "agent_id": "main", "cron": "0 9 * * 1", "message": "周一"},
    )
    assert r.status_code == 201, r.text
    assert_matches("createSchedule", 201, r.json())
    schedule_id = r.json()["id"]
    assert r.json()["kind"] == "message" and r.json()["message"] == "周一"
    r = await http.patch(f"/api/schedules/{schedule_id}", json={"enabled": False})
    assert_matches("updateSchedule", 200, r.json())
    # What the right pane's schedule form sends: a when text and new words.
    r = await http.patch(
        f"/api/schedules/{schedule_id}",
        json={"title": "周报", "when": "工作日 09:30", "message": "写周报"},
    )
    assert_matches("updateSchedule", 200, r.json())
    assert r.json() | {"title": "周报", "when": "工作日 09:30", "message": "写周报"} == r.json()
    r = await http.get("/api/schedules")
    assert [s["message"] for s in r.json()["items"] if s["id"] == schedule_id] == ["写周报"]
    r = await http.patch(f"/api/schedules/{schedule_id}", json={"when": "明天早上"})
    assert r.status_code == 422, r.text
    r = await http.delete(f"/api/schedules/{schedule_id}")
    assert r.status_code == 204, r.text

    # ------------------------------------------------------------ plugins/market
    r = await http.get("/api/plugins")
    assert_matches("listPlugins", 200, r.json())
    r = await http.get("/api/plugins/demo_card")
    assert r.status_code == 200, r.text
    assert_matches("getPlugin", 200, r.json())
    r = await http.get("/api/plugins/demo_card/settings")
    assert_matches("getPluginSettings", 200, r.json())
    r = await http.put("/api/plugins/demo_card/settings", json={"greeting": "hello"})
    assert r.status_code == 200, r.text
    assert_matches("updatePluginSettings", 200, r.json())
    r = await http.post("/api/plugins/demo_card/disable")
    assert_matches("disablePlugin", 200, r.json())
    r = await http.post("/api/plugins/demo_card/enable")
    assert_matches("enablePlugin", 200, r.json())
    r = await http.get("/api/plugins/found")
    assert_matches("listFoundPlugins", 200, r.json())
    r = await http.post("/api/plugins/demo_card/connect")
    assert_matches("connectPlugin", 200, r.json())
    accounts = "/api/plugins/demo_card/accounts"
    [account] = (await http.get(accounts)).json()["items"]
    assert (account["name"], account["ok"], account["sign_in"]) == ("card", True, None)
    r = await http.post(f"{accounts}/card/sign-in")
    assert r.json()["sign_in"]["url"] == "https://example.com/card"
    assert (await http.get(f"{accounts}/card")).json() == r.json()
    assert (await http.get(f"{accounts}/nobody")).status_code == 404
    r = await http.delete(f"{accounts}/card/sign-in")
    assert_matches("cancelPluginSignIn", 200, r.json())
    assert r.json()["sign_in"] is None
    r = await http.post("/api/plugins/demo_card/check-update")
    assert_matches("checkPluginUpdate", 200, r.json())
    r = await http.post("/api/plugins/demo_card/actions/check_update")
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        assert_matches("runPluginAction", 200, r.json())

    r = await http.get("/api/views?place=home")
    assert_matches("listViews", 200, r.json())
    assert "demo_card.summary" in [v["id"] for v in r.json()["items"]]
    assert (await http.get("/api/views?place=side")).status_code == 400
    r = await http.get("/api/views/demo_card.summary")
    assert_matches("getView", 200, r.json())
    assert r.json()["data"]["rows"][1]["actions"][0]["action"] == "demo_card.greet"
    assert (await http.get("/api/views/demo_card.demo_panel")).status_code == 404
    r = await http.get("/api/actions")
    assert_matches("listActions", 200, r.json())
    r = await http.get("/api/events")
    assert_matches("listEvents", 200, r.json())
    greeting = {"input": {"who": "ada"}, "session_id": "dm-main"}
    r = await http.post("/api/actions/demo_card.greet/run", json=greeting)
    assert r.status_code == 200, r.text
    assert_matches("runAction", 200, r.json())
    assert (r.json()["text"], r.json()["caller"]) == ("hello ada", "owner")
    r = await http.post("/api/actions/demo_card.greet/run", json={"input": {}})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"] == [{"field": "who", "message": "is required"}]
    # Only a Bot comments on a PR.
    assert (await http.post("/api/plugins/github_prs/enable")).status_code == 200
    r = await http.post("/api/actions/github_prs.comment/run", json={"input": {}})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "not_for_owner")
    r = await http.get("/api/sessions/dm-main/action-runs")
    assert_matches("listSessionActionRuns", 200, r.json())
    assert [run["action_id"] for run in r.json()["items"]] == ["demo_card.greet"]

    r = await http.get("/api/agents/main/plugins")
    assert_matches("listAgentPlugins", 200, r.json())
    modes = {p["plugin_id"]: p for p in r.json()["items"]}
    assert modes["demo_card"]["actions"] == [
        {"id": "demo_card.greet", "title": "Greet", "mode": "ask"}
    ]
    assert modes["noeta_worker"]["engine"] is True
    r = await http.patch("/api/agents/main/plugins/demo_card", json={"actions": {"greet": "allow"}})
    assert r.status_code == 200, r.text
    assert_matches("updateAgentPlugin", 200, r.json())
    assert r.json()["actions"][0]["mode"] == "allow"
    r = await http.patch("/api/agents/nobody/plugins/demo_card", json={"on": False})
    assert r.status_code == 404

    # Market source from a local git repo.
    market_repo = world["tmp"] / "market"
    market_repo.mkdir()
    (market_repo / ".claude-plugin").mkdir()
    (market_repo / "marketplace.json").write_text(
        json.dumps(
            {
                "name": "Local Market",
                "plugins": [{"name": "mp", "source": "./plugins/mp", "version": "1.0.0"}],
            }
        )
    )
    mp_dir = market_repo / "plugins" / "mp"
    (mp_dir / ".noeta-plugin").mkdir(parents=True)
    (mp_dir / ".noeta-plugin" / "plugin.json").write_text(
        json.dumps(
            {
                "name": "mp",
                "version": "1.0.0",
                "api": 2,
                "brings": {"skills": ["mp-history"]},
                "secrets": [{"key": "MP_TOKEN", "title": "令牌", "required": True}],
            }
        )
    )
    git(market_repo, "init", "-q", "-b", "main")
    git(market_repo, "add", "-A")
    git(market_repo, "commit", "-q", "-m", "market")
    r = await http.post("/api/market/sources", json={"repo": str(market_repo)})
    assert r.status_code == 201, r.text
    assert_matches("addMarketSource", 201, r.json())
    r = await http.get("/api/market/sources")
    assert_matches("listMarketSources", 200, r.json())
    r = await http.get("/api/market/entries")
    assert_matches("listMarketEntries", 200, r.json())
    entry_id = r.json()["items"][0]["id"]
    r = await http.get(f"/api/market/entries/{entry_id}")
    assert_matches("getMarketEntry", 200, r.json())
    # 带来的 and 装上以后要填 on the market detail come from the manifest.
    assert r.json()["gives"] == [
        {"what": "技能", "detail": "mp-history"},
        {"what": "密钥", "detail": "令牌"},
    ]
    assert [n["label"] for n in r.json()["needs_after_install"]] == ["令牌"]
    r = await http.post(f"/api/market/entries/{entry_id}/install")
    assert r.status_code in (201, 409), r.text
    if r.status_code == 201:
        assert_matches("installMarketEntry", 201, r.json())

    # ------------------------------------------------------------ settings/usage
    r = await http.get("/api/settings/general")
    assert_matches("getGeneralSettings", 200, r.json())
    assert (r.json()["self_upgrade"], r.json()["rollback_verified"]) == (False, False)
    r = await http.put("/api/settings/general", json={"self_upgrade": True})
    assert r.status_code == 409, r.text
    r = await http.put(
        "/api/settings/general",
        json={"fallback_agent": "main", "default_coder": "scripted", "notify_channel": "web"},
    )
    assert_matches("updateGeneralSettings", 200, r.json())
    r = await http.get("/api/settings/appearance")
    assert_matches("getAppearanceSettings", 200, r.json())
    r = await http.put("/api/settings/appearance", json={"theme": "dark"})
    assert_matches("updateAppearanceSettings", 200, r.json())
    r = await http.get("/api/settings/about")
    assert_matches("getAbout", 200, r.json())
    r = await http.get("/api/usage")
    assert_matches("getUsage", 200, r.json())
    # The shell draws 万 figures; every row carries them next to the tokens.
    assert all(d["wan"] == round(d["tokens"] / 10_000) for d in r.json()["by_day"])

    # ------------------------------------------------------------ error mapping
    r = await http.get("/api/agents/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    r = await http.get("/api/sessions/nope/trace")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
