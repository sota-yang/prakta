"""Seed step: Models/providers (a scripted provider serving the demo model names), owner
settings (timezone, theme), and machines (the main one plus an offline Mac record).
"""

from __future__ import annotations

from typing import Any

from noeta.testing import ScriptedProvider

from prakta_demo.replay import MODEL
from prakta_demo.world import Seed

SCRIPTED_KIND = "scripted"
SCRIPTED_PROVIDER_NAME = "Demo (scripted)"


def _scripted_factory(**_kwargs: Any) -> ScriptedProvider:
    """Every demo model name is the one replay model the seed steps drive."""
    return MODEL


def _demo_model_names(world: dict[str, Any]) -> list[str]:
    """The default model plus every agent's model, deduplicated in order."""
    names = [str(world["models"]["default_model"])]
    names.extend(str(agent["model"]) for agent in world["agents"])
    return list(dict.fromkeys(names))


def _timezone_name(world: dict[str, Any]) -> str:
    """``Asia/Shanghai (北京时间)`` -> ``Asia/Shanghai``."""
    assumed = str(world["_meta"]["clock"].get("timezone_assumed") or "")
    return assumed.split()[0] or "Asia/Shanghai"


async def _seed_models(seed: Seed) -> None:
    models = seed.container.models
    models.register_provider_factory(SCRIPTED_KIND, _scripted_factory)
    model_names = _demo_model_names(seed.world)
    provider = await models.create_provider(
        {"name": SCRIPTED_PROVIDER_NAME, "kind": SCRIPTED_KIND, "models": model_names}
    )
    seed.ids["provider"] = provider["id"]
    default_model = str(seed.world["models"]["default_model"])
    await models.set_default_model(default_model)
    seed.ids["default_model"] = default_model


async def _seed_settings(seed: Seed) -> None:
    # The owner's clock: what "today" means in usage and schedules.
    await seed.container.usage.save_timezone(_timezone_name(seed.world))


async def _seed_machines(seed: Seed) -> None:
    machines = seed.container.machines
    # Reuse a main machine whose daemon already joined: ensure_local_join
    # rotates the token, which would cut that daemon off at its next reconnect.
    main = next((m for m in await machines.list_machines() if m.get("is_main")), None)
    main_id = str(main["id"]) if main else (await machines.ensure_local_join())["machine_id"]
    main_world = next(m for m in seed.world["machines"] if m.get("is_main"))
    await machines.update_machine(
        main_id,
        name=str(main_world["name"]),
        projects_dir=str(main_world.get("projects_root") or ""),
    )
    seed.ids[str(main_world["id"])] = main_id

    for world_machine in seed.world["machines"]:
        if world_machine.get("is_main"):
            continue
        record = await machines.create_machine(
            server_url="http://127.0.0.1:7820",
            name=str(world_machine["name"]),
            projects_dir=str(world_machine.get("projects_root") or ""),
        )
        # A heartbeat with no live socket marks the record offline rather
        # than "connecting" (the prototype's Mac is shown offline).
        await machines.heartbeat(record["id"], {})
        seed.ids[str(world_machine["id"])] = record["id"]


async def seed(seed: Seed) -> None:
    await _seed_models(seed)
    await _seed_settings(seed)
    await _seed_machines(seed)
