"""Step 1 (setup): scripted models, owner settings and machines."""

from __future__ import annotations

import pytest

from prakta_demo import setup
from prakta_demo.world import Seed

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def seeded(seed: Seed) -> Seed:
    await setup.seed(seed)
    return seed


async def test_default_model_and_scripted_provider(seeded: Seed) -> None:
    models = seeded.container.models
    assert await models.default_model() == "deepseek-v4.1-flash"
    providers = await models.list_providers()
    assert len(providers) == 1
    assert providers[0]["kind"] == "scripted"
    catalog = {m.id for m in await models.list_models()}
    assert catalog == {"deepseek-v4.1-flash"}
    # The factory serves every demo name with a no-network provider.
    assert models.provider_for("deepseek-v4.1-flash") is not None


async def test_owner_timezone(seeded: Seed) -> None:
    usage = seeded.container.usage
    assert usage.timezone_name == "Asia/Shanghai"
    assert str(usage.tz) == "Asia/Shanghai"


async def test_main_machine_renamed_and_mac_offline(seeded: Seed) -> None:
    machines = seeded.container.machines
    listed = await machines.list_machines()
    by_world = {m["id"]: m for m in listed}
    assert set(by_world) == {"main", "mac"}

    main = by_world["main"]
    assert main["name"] == "开发机"
    assert main["is_main"] is True
    assert main["projects_root"] == "~/prakta-projects"

    mac = by_world["mac"]
    assert mac["name"] == "Mac"
    assert mac["is_main"] is False
    assert mac["status"] == "offline"

    assert seeded.real("dev") == "main"
    assert seeded.real("mac") == "mac"
