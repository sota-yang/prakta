"""Step 3 (projects): ten registered repos and nine worktree branches whose diffs
reproduce the world's added/removed counts."""

from __future__ import annotations

import re

import pytest

from prakta_demo import agents, projects, setup
from prakta_demo.world import Seed


def _count(value: str | None) -> int:
    return int(re.sub(r"[^0-9]", "", value or "") or 0)


pytestmark = pytest.mark.asyncio


@pytest.fixture
async def seeded(live_seed: Seed) -> Seed:
    await setup.seed(live_seed)
    await agents.seed(live_seed)
    await projects.seed(live_seed)
    return live_seed


async def test_all_ten_projects_listed(seeded: Seed) -> None:
    listed = await seeded.container.projects.list_projects()
    assert len(listed) == 10
    assert {p["id"] for p in listed} == {p["id"] for p in seeded.world["projects"]}


async def test_nine_branches_with_existing_worktrees(seeded: Seed) -> None:
    main_id = seeded.real("dev")
    handle = await seeded.container.machines.get(main_id)
    world_branches = seeded.world["branches"]
    found = 0
    for world_branch in world_branches:
        branch_id = seeded.real(str(world_branch["id"]))
        branch = await seeded.container.projects.get_branch(branch_id)
        assert branch["name"] == world_branch["name"]
        assert branch["project_id"] == world_branch["project_id"]
        assert branch["listed_as"] == world_branch["listed_as"]
        assert await handle.exists(branch["worktree_path"])
        found += 1
    assert found == 9


async def test_fix_502_diff_matches_world_counts(seeded: Seed) -> None:
    branch_id = seeded.real("relaydesk/fix-502")
    diff = await seeded.container.projects.diff(branch_id)
    assert diff["added"] == 38
    assert diff["removed"] == 9


async def test_every_branch_diff_matches_its_world_counts(seeded: Seed) -> None:
    for world_branch in seeded.world["branches"]:
        changes = world_branch.get("changes") or {}
        diff = await seeded.container.projects.diff(seeded.real(str(world_branch["id"])))
        assert diff["added"] == _count(changes.get("added"))
        assert diff["removed"] == _count(changes.get("removed"))
