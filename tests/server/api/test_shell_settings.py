"""What the shell keeps on the server, and the model of a coding conversation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from prakta_sdk import CheckResult, ModelInfo
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio

MODELS = (
    ModelInfo("small", "Small", ("low", "medium"), default_effort="low"),
    ModelInfo("main", "Main", ("medium", "xhigh"), default=True),
)


async def use_models(world: dict[str, Any], *models: ModelInfo) -> None:
    engine = world["worker"]

    async def check(machine: Any) -> CheckResult:
        return CheckResult(installed=True, version="1", logged_in=True, models=models)

    engine.check = check
    machine = world["container"].machines.connected_ids().pop()
    await world["container"].workers.check("scripted", machine)


async def test_the_looks_are_saved_one_by_one(world: dict[str, Any]) -> None:
    http = world["http"]
    r = await http.put("/api/settings/appearance", json={"theme": "dark"})
    assert_matches("updateAppearanceSettings", 200, r.json())
    assert r.json()["theme"] == "dark"
    assert (r.json()["movement"], r.json()["hidden_views"]) == (True, [])
    quiet = {"movement": False, "hidden_views": ["news.news@page"]}
    r = await http.put("/api/settings/appearance", json=quiet)
    assert {k: r.json()[k] for k in quiet} == quiet
    for bad in (
        {},
        {"theme": "neon"},
        {"movement": "no"},
        {"hidden_views": ["news.news"]},
    ):
        assert (await http.put("/api/settings/appearance", json=bad)).status_code == 422
    assert (await http.get("/api/settings/appearance")).json()["theme"] == "dark"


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
