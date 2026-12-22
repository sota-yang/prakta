"""The built-in plugins of this repo, found as installed packages through
their entry points and run through the facade."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from referencing import Registry, Resource

from prakta.plugins import PluginConflict, Plugins, from_directory, load, unload

REPO = Path(__file__).resolve().parents[3]
EVENTS = json.loads((REPO / "schemas" / "events.schema.json").read_text())
SHAPE = jsonschema.Draft202012Validator(
    {"$ref": f"{EVENTS['$id']}#/$defs/Shape"},
    registry=Registry().with_resource(EVENTS["$id"], Resource.from_contents(EVENTS)),
)
BUILT_INS = {
    "branch_panels": "capability",
    "github_prs": "connection",
    "memory_tidy": "capability",
    "news": "card",
}


BUILTIN_DIRECTORIES = sorted(path.name for path in (REPO / "plugins").iterdir() if path.is_dir())


@pytest.mark.parametrize("name", BUILTIN_DIRECTORIES)
def test_every_builtin_directory_validates_and_loads_independently(name: str) -> None:
    found = next(f for f in from_directory(REPO / "plugins") if f.name == name)
    assert found.problems == ()
    loaded = load(found)
    try:
        assert loaded.name == name
        assert found.contributions
    finally:
        unload(loaded)


async def test_built_in_plugins_load_and_contribute(make_plugins: Any) -> None:
    plugins: Plugins = make_plugins(entry_points=None)
    await plugins.start()

    listed = {p["id"]: p for p in await plugins.list_installed()}
    for name, kind in BUILT_INS.items():
        item = listed[name]
        assert (item["kind"], item["bundled"], item["source"]) == (kind, True, "entrypoint")
        assert item["loaded"] and item["problems"] == [], item["problems"]
    assert listed["github_prs"]["name"] == "GitHub"

    cards = {c["id"]: c for c in await plugins.cards()}
    assert cards["pr"]["plugin_id"] == "github_prs" and cards["pr"]["title"] == "等你看的 PR"
    assert cards["news"]["plugin_id"] == "news"
    branch = {p["id"]: p["plugin_id"] for p in await plugins.panels_for("branch")}
    assert branch == {"changes": "branch_panels", "files": "branch_panels", "pr": "github_prs"}
    jobs = [(j.plugin, j.name, j.default_schedule) for j in await plugins.jobs()]
    assert ("memory_tidy", "tidy", "0 4 * * *") in jobs

    news = await plugins.card_data("news")
    SHAPE.validate(news["data"])
    assert news["data"] == {"type": "rows", "rows": [], "title": ""}
    no_machine = await plugins.card_data("pr")
    SHAPE.validate(no_machine["data"])
    assert no_machine["data"]["text"] == (
        "card pr failed: RuntimeError: no machine is connected to run gh on"
    )
    settings = await plugins.settings("memory_tidy")
    assert "USER.md" in settings["values"]["prompt"]
    assert "不要加 `--include-outsider`" in settings["values"]["prompt"]

    with pytest.raises(PluginConflict):
        await plugins.uninstall("news")
