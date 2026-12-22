"""Seed step: Agents (SOUL.md with model/machine/color header, memory, skills, a reviewer change in
git history), USER.md, and data-dir skills.
"""

# the demo world is Chinese copy; full-width punctuation is data

from __future__ import annotations

import json
from typing import Any

from prakta.agents.values import OWNER
from prakta_demo.world import Seed

#: The bullet review added to cs's SOUL.md in the prototype's weekly review
#: (demo-flows.md 11:04). The world's body already contains it as the
#: post-review state, so the seed lays the pre-review body first and lets
#: ``review`` add this line back, producing a revertable reviewer commit.
REVIEW_ADDED_LINE = "- 客户报错，先查上游状态和最近 1 小时的错误日志，再回客户。"


def _soul_text(frontmatter_raw: str, body: str) -> str:
    """The full SOUL.md bytes: the world's verbatim frontmatter plus body."""
    return f"---\n{frontmatter_raw}\n---\n{body}"


def _memory_file(entry: dict[str, Any]) -> str:
    """The prototype memory-file layout: frontmatter name/description, the
    text, then ``date　source`` (demo-data-model.md 2.4)."""
    description = json.dumps(str(entry["text"]), ensure_ascii=False)
    return (
        f"---\n"
        f"name: {entry['id']}\n"
        f"description: {description}\n"
        f"---\n"
        f"{entry['text']}\n\n"
        f"{entry['date']}　{entry['source']}\n"
    )


def _memory_index(entries: list[dict[str, Any]]) -> str:
    lines = [f"- {entry['date']} {entry['text']}（{entry['source']}）" for entry in entries]
    return "\n".join(lines) + "\n"


def _skill_file_content(skill: dict[str, Any], file_record: dict[str, Any]) -> str:
    content = str(file_record["content"])
    if file_record["path"] != "SKILL.md" or content.lstrip().startswith("---"):
        return content
    rendered = str(skill.get("frontmatter_rendered") or "").strip()
    if not rendered:
        return content
    return f"---\n{rendered}\n---\n\n{content}"


async def _seed_agent(seed: Seed, world_agent: dict[str, Any]) -> None:
    agents = seed.container.agents
    agent_id = str(world_agent["id"])
    soul = world_agent["soul"]
    frontmatter_raw = str(soul["frontmatter_raw"])
    body = str(soul["body_md"])

    try:
        await agents.get_agent(agent_id)
    except KeyError:
        await agents.create_agent(
            agent_id,
            name=str(soul["frontmatter"]["name"]),
            description=str(soul["frontmatter"].get("description") or ""),
            model=str(world_agent.get("model") or None),
        )

    # cs is seeded as it stood before review's 11:04 edit; review re-adds
    # the line afterwards under its own author.
    seeded_body = body
    if agent_id == "cs":
        seeded_body = body.replace(REVIEW_ADDED_LINE + "\n", "")
    await agents.write_soul(agent_id, _soul_text(frontmatter_raw, seeded_body), author=OWNER)
    if world_agent.get("icon"):
        await agents.set_header(agent_id, "icon", str(world_agent["icon"]), author=OWNER)
    seed.ids[agent_id] = agent_id


async def _seed_memory(seed: Seed, world_agent: dict[str, Any]) -> None:
    memory = world_agent.get("memory") or {}
    entries = memory.get("entries") or []
    if not entries:
        return
    agents = seed.container.agents
    agent_id = str(world_agent["id"])
    for entry in entries:
        await agents.write_file(str(entry["path"]), _memory_file(entry), author=agent_id)
    await agents.write_file(str(memory["index_path"]), _memory_index(entries), author=agent_id)


async def _seed_agent_skills(
    seed: Seed, world_agent: dict[str, Any], skills_by_id: dict[str, Any]
) -> None:
    agents = seed.container.agents
    agent_id = str(world_agent["id"])
    for skill_id in world_agent.get("skills") or []:
        skill = skills_by_id[str(skill_id)]
        name = str(skill["name"])
        for file_record in skill["files"]:
            relative = str(file_record["path"])
            path = f"agents/{agent_id}/skills/{name}/{relative}"
            await agents.write_file(path, _skill_file_content(skill, file_record), author=OWNER)


async def _seed_reviewer_edit(seed: Seed) -> None:
    cs = next(agent for agent in seed.world["agents"] if agent["id"] == "cs")
    body = str(cs["soul"]["body_md"])
    commit = await seed.container.agents.write_soul_body("cs", body, author="review")
    if commit is None:  # pragma: no cover - the line must differ from the base seed
        raise RuntimeError("reviewer edit did not create a commit")


async def _seed_user_md(seed: Seed) -> None:
    content = str(seed.world["owner"]["user_md"]["body_md"])
    await seed.container.agents.write_user_md(content, author=OWNER)


async def _seed_global_skills(seed: Seed, skills_by_id: dict[str, Any]) -> None:
    """Skills with scope ``all`` live in the data-dir ``skills/`` tree, which
    Agents.write_file does not address (it only allows USER.md and
    ``agents/<id>/``) and the data-dir gitignore excludes; write them straight
    into the data directory the skill dirs point at."""
    data_dir = seed.container.agents.data_dir
    for skill in seed.world["skills"]:
        if skill.get("scope") != "all":
            continue
        name = str(skill["name"])
        for file_record in skill["files"]:
            target = data_dir / "skills" / name / str(file_record["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_skill_file_content(skill, file_record), encoding="utf-8")


async def seed(seed: Seed) -> None:
    skills_by_id = {str(skill["id"]): skill for skill in seed.world["skills"]}
    for world_agent in seed.world["agents"]:
        await _seed_agent(seed, world_agent)
        await _seed_memory(seed, world_agent)
        await _seed_agent_skills(seed, world_agent, skills_by_id)
    await _seed_reviewer_edit(seed)
    await _seed_user_md(seed)
    await _seed_global_skills(seed, skills_by_id)
    await seed.container.agents.reload()
