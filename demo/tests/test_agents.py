"""Step 2 (agents): the four agents, memory, skills, USER.md and the review edit."""

# Chinese copy is asserted verbatim from the world

from __future__ import annotations

from pathlib import Path

import pytest

from prakta_demo import agents, setup
from prakta_demo.world import Seed

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def seeded(seed: Seed) -> Seed:
    await setup.seed(seed)
    await agents.seed(seed)
    return seed


EXPECTED = {
    "main": ("主 Bot", "violet", "deepseek-v4.1-flash"),
    "cs": ("relaydesk 客服", "teal", "deepseek-v4.1-flash"),
    "work": ("工作", "blue", "deepseek-v4.1-flash"),
    "review": ("评审", "pink", "deepseek-v4.1-flash"),
}


async def test_four_agents_with_colors_and_models(seeded: Seed) -> None:
    infos = {info.id: info for info in await seeded.container.agents.list_agents()}
    assert set(infos) == set(EXPECTED)
    for agent_id, (name, color, model) in EXPECTED.items():
        info = infos[agent_id]
        assert info.name == name
        assert info.color == color
        assert info.model == model
    assert infos["main"].is_owner_assistant is True
    assert infos["cs"].machine == "开发机"


async def test_memory_files_and_index(seeded: Seed) -> None:
    cs = seeded.world["agents"][1]
    entries = cs["memory"]["entries"]
    for entry in entries:
        content = await seeded.container.agents.read_file(str(entry["path"]))
        assert entry["text"] in content
        assert entry["source"] in content
        assert entry["date"] in content
    index = await seeded.container.agents.read_file(str(cs["memory"]["index_path"]))
    for entry in entries:
        assert entry["text"] in index


async def test_agent_scoped_skills(seeded: Seed) -> None:
    info = await seeded.container.agents.get_agent("cs")
    assert info.skills == ("relaydesk-ops",)
    skill_md = await seeded.container.agents.read_file("agents/cs/skills/relaydesk-ops/SKILL.md")
    assert "name: relaydesk-ops" in skill_md
    assert "relaydesk user" in skill_md
    assert (
        await seeded.container.agents.read_file(
            "agents/cs/skills/relaydesk-ops/references/upstreams.md"
        )
        != ""
    )
    work = await seeded.container.agents.get_agent("work")
    assert work.skills == ("ops-oncall",)


async def test_data_dir_skills_scope_all(seeded: Seed) -> None:
    skills_dir: Path = seeded.container.agents.data_dir / "skills"
    skill_md = skills_dir / "write-documents" / "SKILL.md"
    assert skill_md.is_file()
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---\nname: write-documents\n")
    assert "结论放第一句" in text
    assert (skills_dir / "write-documents" / "references" / "report.md").is_file()
    assert (skills_dir / "write-documents" / "templates" / "slides.html").is_file()
    # Agent-scoped skills must not leak into the shared tree.
    assert not (skills_dir / "relaydesk-ops").exists()


async def test_reviewer_commit_in_cs_soul_history_with_revert(seeded: Seed) -> None:
    path = "agents/cs/SOUL.md"
    history = await seeded.container.agents.history(path)
    reviewers = [commit for commit in history if commit.author == "review"]
    assert len(reviewers) == 1
    reviewer = reviewers[0]
    current = await seeded.container.agents.read_soul("cs")
    assert "客户报错，先查上游状态和最近 1 小时的错误日志，再回客户。" in current.body

    # Reverting the reviewer commit restores the pre-review body.
    reverted = await seeded.container.agents.revert(path, reviewer.id)
    assert reverted is not None
    soul = await seeded.container.agents.read_soul("cs")
    assert "客户报错，先查上游状态和最近 1 小时的错误日志，再回客户。" not in soul.body


async def test_user_md_matches_world(seeded: Seed) -> None:
    expected = str(seeded.world["owner"]["user_md"]["body_md"])
    assert await seeded.container.agents.read_user_md() == expected
    commit = (await seeded.container.agents.history("USER.md"))[0]
    assert commit.author == "owner"


async def test_world_ids_mapped(seeded: Seed) -> None:
    for agent in seeded.world["agents"]:
        assert seeded.real(str(agent["id"])) == str(agent["id"])


async def test_agents_carry_the_world_icons(seed: Seed) -> None:
    await setup.seed(seed)
    await agents.seed(seed)
    icons = {a.id: a.icon for a in await seed.container.agents.list_agents()}
    assert icons["cs"] == "headset" and icons["review"] == "eye"
