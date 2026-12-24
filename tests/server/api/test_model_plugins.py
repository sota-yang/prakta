"""Which models there are follows the plugins, also right after a restart."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from typing import Any

import pytest

import prakta_sdk
from prakta.app import build_container

MODULE = """\
import asyncio

import prakta_sdk

ASKED = asyncio.Event()
ANSWER = asyncio.Event()


async def relay(ctx):
    if ctx.settings["slow"]:
        ASKED.set()
        await ANSWER.wait()
    return prakta_sdk.ModelSource(
        api="anthropic", base_url="http://relay.invalid", models=(prakta_sdk.SourceModel("big"),)
    )
"""


def write_relay(world: dict[str, Any]) -> str:
    """The module of a plugin that brings models; another one for each test."""
    module = f"relay_models_{uuid.uuid4().hex[:8]}"
    folder = world["config"].data_dir / "plugins" / "relay"
    (folder / ".noeta-plugin").mkdir(parents=True)
    manifest = {
        "name": "relay",
        "version": "1.0.0",
        "title": "Relay",
        "api": prakta_sdk.API,
        "settings": [{"key": "slow", "title": "Slow", "type": "boolean", "default": False}],
        "brings": {"models": [{"name": "relay", "run": f"{module}:relay"}]},
    }
    (folder / ".noeta-plugin" / "plugin.json").write_text(json.dumps(manifest))
    (folder / f"{module}.py").write_text(MODULE)
    return module


async def test_a_restarted_server_knows_what_its_models_were_read_with(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_relay(world)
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


async def test_a_source_switched_off_while_it_is_asked_leaves_no_models(
    world: dict[str, Any],
) -> None:
    module = write_relay(world)
    container = world["container"]
    await container.plugins.sync_installs()
    await container.plugins.update_settings("relay", {"slow": True})
    on = asyncio.create_task(container.plugins.enable("relay"))
    async with asyncio.timeout(20):
        while module not in sys.modules:
            await asyncio.sleep(0.01)
        relay = sys.modules[module]
        await relay.ASKED.wait()
        off = asyncio.create_task(container.plugins.disable("relay"))
        await asyncio.sleep(0.2)
        relay.ANSWER.set()
        await asyncio.gather(on, off)
    assert "big" not in [m.id for m in container.models.list_models()]
