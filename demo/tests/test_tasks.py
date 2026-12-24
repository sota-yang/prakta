"""The world's tasks: what they handed over, the Worker and the open question."""

from __future__ import annotations

import pytest

from prakta_demo import agents, extras, projects, setup, tasks
from prakta_demo.world import Seed

pytestmark = pytest.mark.asyncio


async def test_tasks_show_every_state_with_what_came_out(live_seed: Seed) -> None:
    for step in (setup, agents, projects, extras, tasks):
        await step.seed(live_seed)
    container = live_seed.container

    async def task(world_id: str) -> dict[str, object]:
        return await container.tasks.get(live_seed.real(world_id))

    feedback, traffic, quota = [await task(i) for i in ("k-feedback", "k-traffic", "k-quota")]
    assert (feedback["state"], feedback["seen"]) == ("done", True)
    assert (traffic["state"], traffic["seen"]) == ("done", False)
    assert quota["state"] == "waiting"
    # The Worker's report, which came after what the Bot said on its own.
    assert str(quota["result"]).startswith("**做了**")

    [report] = await container.outputs.of_session(live_seed.real("k-feedback"))
    [page] = await container.outputs.of_session(live_seed.real("k-traffic"))
    [changes] = await container.outputs.of_session(live_seed.real("k-quota"))
    assert [report["kind"], page["kind"], changes["kind"]] == ["text", "page", "changes"]
    [ask] = await container.asks.list_open()
    assert ask["question"] == "额度页的提示合并吗？"
