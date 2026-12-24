from __future__ import annotations

from pathlib import Path

from prakta_sdk.skills import SERVER_ONLY_SKILLS, skill_folders

SEED = Path(__file__).parents[2] / "server/prakta/agents/seed/skills"


def _skill(root: Path, name: str) -> None:
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n")


def test_exclude_drops_server_only_skills(tmp_path: Path) -> None:
    src = tmp_path / "skills"
    _skill(src, "prakta-conversations")
    _skill(src, "telegram-history")

    assert set(skill_folders([src])) == {"prakta-conversations", "telegram-history"}
    kept = skill_folders([src], exclude=SERVER_ONLY_SKILLS)
    assert set(kept) == {"telegram-history"}


def test_no_skill_prakta_brings_reaches_a_worker() -> None:
    """They name ``prakta`` and tools a Worker does not have."""
    brought = {folder.name for folder in SEED.iterdir() if folder.is_dir()}
    assert brought and brought <= SERVER_ONLY_SKILLS
