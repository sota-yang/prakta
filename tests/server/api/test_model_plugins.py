"""Which models there are follows the plugins, also right after a restart."""

from __future__ import annotations

import json
from typing import Any

import pytest

import prakta_sdk
from prakta.app import build_container

MODULE = """\
import prakta_sdk


async def relay(ctx):
    return prakta_sdk.ModelSource(
        api="anthropic", base_url="http://relay.invalid", models=(prakta_sdk.SourceModel("big"),)
    )
"""


async def test_a_restarted_server_knows_what_its_models_were_read_with(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = world["config"].data_dir / "plugins" / "relay"
    (folder / ".noeta-plugin").mkdir(parents=True)
    manifest = {
        "name": "relay",
        "version": "1.0.0",
        "title": "Relay",
        "api": prakta_sdk.API,
        "brings": {"models": [{"name": "relay", "run": "relay_models:relay"}]},
    }
    (folder / ".noeta-plugin" / "plugin.json").write_text(json.dumps(manifest))
    (folder / "relay_models.py").write_text(MODULE)
    await world["container"].plugins.sync_installs()
    await world["container"].plugins.enable("relay")

    again = build_container(world["config"].database_url, world["config"])
    await again.db.open()
    read, reads = again.plugins.model_sources, []

    async def counted() -> Any:
        reads.append(1)
        return await read()

    monkeypatch.setattr(again.plugins, "model_sources", counted)
    try:
        await again.auth.initialize()
        await again.plugins.start()
        await again.models.start()
        assert [m.id for m in again.models.list_models()] == ["big"]
        await again.plugins.disable("demo_card")
        assert len(reads) == 1
        await again.plugins.disable("relay")
        assert again.models.list_models() == []
    finally:
        await again.models.stop()
        await again.db.close()
