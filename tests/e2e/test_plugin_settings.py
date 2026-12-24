"""A saved plugin setting reaches the worker the next session starts with."""

from __future__ import annotations

from prakta.app import Container
from tests import scripted_models


async def test_saved_settings_reach_the_worker(container: Container) -> None:
    await container.plugins.enable("claude_code")
    await container.plugins.update_settings("claude_code", {"model": "relay-model"})
    [worker] = [w for w in await container.workers.list_workers() if w["name"] == "claude_code"]
    assert worker["models"][0]["id"] == "relay-model"


async def test_disabling_a_channel_plugin_stops_its_channel(container: Container) -> None:
    assert "telegram" not in await container.routing.active_channels()
    await container.plugins.enable("telegram")
    assert "telegram" in await container.routing.active_channels()
    await container.plugins.disable("telegram")
    assert "telegram" not in await container.routing.active_channels()


async def test_a_default_model_set_after_start_reaches_the_agents(container: Container) -> None:
    from noeta.testing import ScriptedProvider

    await scripted_models.connect(container.models, ScriptedProvider(), "picked-later")
    assert container.noeta_host.default_model == "picked-later"
