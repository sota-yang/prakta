"""What the shell keeps on the server (mode, quick tiers), and the suggestion
of who should take a new conversation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from prakta_sdk import CheckResult, ModelInfo
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio

MODELS = (
    ModelInfo("small", "Small", ("low", "medium"), tier="fast", default_effort="low"),
    ModelInfo("main", "Main", ("medium", "xhigh"), default=True),
)


async def use_models(world: dict[str, Any], *models: ModelInfo) -> None:
    engine = world["worker"]

    async def check(machine: Any) -> CheckResult:
        return CheckResult(installed=True, version="1", logged_in=True, models=models)

    engine.check = check
    machine = world["container"].machines.connected_ids().pop()
    await world["container"].workers.check("scripted", machine)


async def test_mode_and_theme_are_saved_apart(world: dict[str, Any]) -> None:
    http = world["http"]
    assert (await http.get("/api/settings/appearance")).json()["mode"] == "simple"
    r = await http.put("/api/settings/appearance", json={"theme": "dark"})
    r = await http.put("/api/settings/appearance", json={"mode": "pro"})
    assert_matches("updateAppearanceSettings", 200, r.json())
    assert (r.json()["theme"], r.json()["mode"]) == ("dark", "pro")
    for bad in ({}, {"mode": "expert"}, {"mode": "simple", "theme": "neon"}):
        assert (await http.put("/api/settings/appearance", json=bad)).status_code == 422
    assert (await http.get("/api/settings/appearance")).json()["mode"] == "pro"


async def test_quick_tiers_come_from_the_default_coder_until_set(world: dict[str, Any]) -> None:
    http = world["http"]
    await use_models(world, *MODELS)
    await http.put("/api/settings/general", json={"default_coder": "scripted"})

    async def tiers() -> dict[str, tuple[str, str | None, bool]]:
        general = (await http.get("/api/settings/general")).json()
        assert_matches("getGeneralSettings", 200, general)
        return {t["tier"]: (t["model"], t["effort"], t["custom"]) for t in general["quick_tiers"]}

    # The model marked for a tier; else the default one, at its nearest effort.
    assert await tiers() == {
        "fast": ("small", "low", False),
        "balanced": ("main", "medium", False),
        "deep": ("main", "medium", False),
    }
    chosen = {"worker": "scripted", "model": "main", "effort": "xhigh"}
    r = await http.put("/api/settings/general", json={"quick_tiers": {"deep": chosen}})
    assert r.status_code == 200, r.text
    assert (await tiers())["deep"] == ("main", "xhigh", True)
    for bad in (
        {"deep": {**chosen, "model": "gone"}},
        {"deep": {**chosen, "effort": "low"}},
        {"instant": chosen},
    ):
        r = await http.put("/api/settings/general", json={"quick_tiers": bad})
        assert r.status_code == 422, bad

    # A saved model the engine no longer offers counts as unset.
    await use_models(world, MODELS[0])
    assert (await tiers())["deep"] == ("small", "medium", False)
    await use_models(world, *MODELS)
    await http.put("/api/settings/general", json={"quick_tiers": {"deep": None}})
    assert (await tiers())["deep"] == ("main", "medium", False)


async def test_a_new_conversation_gets_a_suggested_target(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, container = world["http"], world["container"]
    machine = container.machines.connected_ids().pop()
    project = await container.projects.create_project(
        {"machine_id": machine, "path": str(world["repo"])}
    )
    answers: list[Any] = []
    asked: list[dict[str, Any]] = []

    async def complete(system: str, text: str, **_: Any) -> str:
        asked.append(json.loads(text))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    monkeypatch.setattr(container.models, "complete", complete)

    async def pick(text: str = "把 README 补全") -> dict[str, Any]:
        r = await http.post("/api/sessions/target", json={"text": text})
        assert r.status_code == 200, r.text
        assert_matches("pickSessionTarget", 200, r.json())
        return r.json()

    answers.append(
        {"target": "worker:scripted", "project_id": project["id"], "reason": "这是改代码的事"}
    )
    assert await pick() == {
        "kind": "worker",
        "id": "scripted",
        "project_id": project["id"],
        "reason": "这是改代码的事",
        "picked": True,
    }
    assert {"agent:main", "worker:scripted"} <= {t["target"] for t in asked[0]["targets"]}

    # A project the owner does not have is dropped rather than passed on.
    answers.append({"target": "worker:scripted", "project_id": "made-up", "reason": ""})
    assert (await pick())["project_id"] is None

    fallback = {"kind": "agent", "id": "main", "project_id": None, "reason": "", "picked": False}
    for unusable in (LookupError("no model"), "not json", {"target": "agent:nobody"}):
        answers.append(unusable)
        assert await pick() == fallback
    assert (await http.post("/api/sessions/target", json={"text": " "})).status_code == 422
    assert (await http.get("/api/sessions")).json()["items"] == []


async def test_a_coding_conversation_changes_model_and_effort(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    await use_models(world, *MODELS, ModelInfo("plain", "Plain"))
    configured: list[tuple[str, str]] = []
    repo: Path = world["repo"]
    machine = container.machines.connected_ids().pop()
    project = await container.projects.create_project({"machine_id": machine, "path": str(repo)})
    session_id = await container.workers.start(
        "scripted", project_id=project["id"], prompt="hi", model="main", effort="medium"
    )

    async def configure(*, model: str, effort: str) -> None:
        configured.append((model, effort))

    r = await http.patch(f"/api/sessions/{session_id}", json={"model": "small", "effort": "low"})
    assert r.status_code == 409, r.text  # this engine cannot
    world["worker"].runs[0].configure = configure
    r = await http.patch(f"/api/sessions/{session_id}", json={"model": "small", "effort": "low"})
    assert_matches("updateSession", 200, r.json())
    assert (r.json()["model"], r.json()["effort"]) == ("small", "low")
    r = await http.patch(f"/api/sessions/{session_id}", json={"effort": "xhigh"})
    assert r.json()["effort"] == "xhigh"
    # A model without efforts: what was picked is kept and the engine gets none.
    r = await http.patch(f"/api/sessions/{session_id}", json={"model": "plain"})
    assert (r.json()["model"], r.json()["effort"]) == ("plain", "xhigh")
    r = await http.patch(f"/api/sessions/{session_id}", json={"model": "plain", "effort": None})
    assert_matches("updateSession", 200, r.json())
    assert (r.json()["model"], r.json().get("effort")) == ("plain", None)
    assert configured[0] == ("small", "low")
    assert configured[-2:] == [("plain", ""), ("plain", "")]
