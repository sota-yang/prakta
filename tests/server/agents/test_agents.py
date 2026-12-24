"""The agents block through its facade: real files, real git, real noeta parsing."""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import subprocess
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import cast

import pytest

from prakta.agents import OWNER, AgentExists, Agents, InvalidAgentFile, RevertConflict
from prakta.db import Database
from prakta.models import Models
from prakta.noeta_host import AgentSpec, NoetaHost


class SpyHost(NoetaHost):
    """The real (unstarted) noeta host, counting agent swaps."""

    def __init__(self, root: Path) -> None:
        super().__init__(
            Database("postgresql://unused"),
            cast(Models, None),
            secrets_path=root / "secrets.json",
            work_dir=root / "work",
        )
        self.swaps: list[list[str]] = []

    async def replace_agents(self, agents: Sequence[AgentSpec]) -> None:
        await super().replace_agents(agents)
        self.swaps.append([a.id for a in agents])


@pytest.fixture
async def setup(tmp_path: Path) -> tuple[Agents, SpyHost]:
    host = SpyHost(tmp_path)
    agents = Agents(Database("postgresql://unused"), host, data_dir=tmp_path / "data")
    await agents.initialize()
    return agents, host


def git(agents: Agents, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=agents.data_dir, check=True, capture_output=True, text=True
    ).stdout


def commit_count(agents: Agents) -> int:
    return int(git(agents, "rev-list", "--count", "HEAD").strip())


SOUL = """---
name: relaydesk 客服
description: 替主人回 relaydesk 用户群
model: deepseek-v4.1-flash
machine: 开发机
color: teal
mcpServers:
  - github
  - search: {command: search-mcp}
---
## 你是谁
你是 relaydesk 的客服。
"""


async def test_first_start_creates_the_assistant_and_the_repo(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, _ = setup
    data = agents.data_dir
    assert (data / "USER.md").read_text() == ""
    assert (data / "agents/main/memory/MEMORY.md").exists()
    assert (data / "agents/main/skills").is_dir()
    for sub in ("skills", "plugins", "plugin-data"):
        assert (data / sub).is_dir()
    main = await agents.get_agent("main")
    assert main.name == "主 Bot" and main.is_owner_assistant and main.color == "violet"
    assert git(agents, "log", "--format=%an").split() == [OWNER]
    tracked = set(git(agents, "ls-files").split())
    assert tracked == {
        ".gitignore",
        "USER.md",
        "agents/main/SOUL.md",
        "agents/main/memory/MEMORY.md",
    }

    (data / "plugin-data" / "x.json").write_text("{}")
    await agents.initialize()
    assert commit_count(agents) == 1
    assert git(agents, "status", "--porcelain") == ""


async def test_first_start_lays_out_the_shipped_skills(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    shipped = resources.files("prakta.agents").joinpath("seed/skills")
    installed = agents.data_dir / "skills"
    assert [skill.name for skill in installed.iterdir()] == ["prakta"]
    main = (installed / "prakta/SKILL.md").read_text()
    assert main == shipped.joinpath("prakta/SKILL.md").read_text("utf-8")
    # What it sends a Bot to read is there, and nothing lies there unnamed.
    named = set(re.findall(r"\]\(([\w-]+\.md)\)", main))
    assert named == {f.name for f in (installed / "prakta").iterdir()} - {"SKILL.md"}
    assert (agents.data_dir / "seeded-skills.json").exists()


@pytest.fixture
def seed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in for the shipped seed skills: ``tool/SKILL.md``."""
    root = tmp_path / "seed-skills"
    (root / "tool").mkdir(parents=True)
    monkeypatch.setattr("prakta.agents.facade.BUILTIN_SKILLS", root)
    return root / "tool" / "SKILL.md"


async def _start(tmp_path: Path) -> Agents:
    agents = Agents(Database("postgresql://unused"), SpyHost(tmp_path), data_dir=tmp_path / "data")
    await agents.initialize()
    return agents


async def test_seed_skills_written_refreshed_and_owner_edits_kept(
    tmp_path: Path, seed: Path, caplog: pytest.LogCaptureFixture
) -> None:
    seed.write_text("v1\n")
    agents = await _start(tmp_path)
    installed = agents.data_dir / "skills/tool/SKILL.md"
    assert installed.read_text() == "v1\n"

    # Never edited: a newer shipped version replaces it, and a new file appears.
    seed.write_text("v2\n")
    (seed.parent / "extra.md").write_text("more\n")
    await agents.initialize()
    assert installed.read_text() == "v2\n"
    assert (installed.parent / "extra.md").read_text() == "more\n"

    # Edited by the owner: kept, logged once.
    installed.write_text("mine\n")
    seed.write_text("v3\n")
    with caplog.at_level("WARNING", logger="prakta.agents"):
        await agents.initialize()
        await agents.initialize()
    assert installed.read_text() == "mine\n"
    assert [r.getMessage() for r in caplog.records].count(
        "skills/tool/SKILL.md was edited after Prakta wrote it; kept it instead of the newer "
        "built-in version"
    ) == 1

    # Deleted by the owner after Prakta wrote it: not brought back.
    (installed.parent / "extra.md").unlink()
    await agents.initialize()
    assert not (installed.parent / "extra.md").exists()


async def test_unrecorded_seed_skill_is_refreshed_only_when_a_shipped_version(
    tmp_path: Path, seed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = "an old shipped version\n"
    monkeypatch.setattr(
        "prakta.agents.facade.SHIPPED_SKILL_HASHES",
        frozenset({hashlib.sha256(old.encode()).hexdigest()}),
    )
    (seed.parent.parent / "other").mkdir()
    (seed.parent.parent / "other" / "SKILL.md").write_text("new other\n")
    seed.write_text("new tool\n")
    skills = tmp_path / "data" / "skills"
    (skills / "tool").mkdir(parents=True)
    (skills / "tool" / "SKILL.md").write_text(old)
    (skills / "other").mkdir()
    (skills / "other" / "SKILL.md").write_text("an owner's own text\n")

    await _start(tmp_path)

    assert (skills / "tool" / "SKILL.md").read_text() == "new tool\n"
    assert (skills / "other" / "SKILL.md").read_text() == "an owner's own text\n"


async def test_a_skill_prakta_no_longer_brings_goes_unless_edited(
    tmp_path: Path, seed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed.write_text("v1\n")
    (seed.parent.parent / "old").mkdir()
    (seed.parent.parent / "old" / "SKILL.md").write_text("old\n")
    agents = await _start(tmp_path)
    old = agents.data_dir / "skills" / "old"
    assert old.is_dir()

    shutil.rmtree(seed.parent.parent / "old")
    monkeypatch.setattr("prakta.agents.facade.RETIRED_SKILLS", ("old/SKILL.md",))
    (old / "SKILL.md").write_text("mine\n")
    await agents.initialize()
    await agents.initialize()
    assert (old / "SKILL.md").read_text() == "mine\n"

    # Back to what Prakta wrote, from an install that kept no record of it.
    (old / "SKILL.md").write_text("old\n")
    monkeypatch.setattr(
        "prakta.agents.facade.SHIPPED_SKILL_HASHES",
        frozenset({hashlib.sha256(b"old\n").hexdigest()}),
    )
    await agents.initialize()
    assert not old.exists() and (agents.data_dir / "skills/tool/SKILL.md").exists()


async def test_soul_is_parsed_with_noeta_and_named_by_directory(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, host = setup
    created = await agents.create_agent("cs", name="placeholder")
    assert created.color == "olive"  # first unused palette colour (main is violet)
    await agents.write_soul("cs", SOUL)

    cs = await agents.get_agent("cs")
    assert cs.name == "relaydesk 客服"
    assert cs.model == "deepseek-v4.1-flash"
    assert cs.machine == "开发机"
    assert cs.color == "teal"
    assert cs.mcp_servers == ("github", "search")
    specs = {s.id: s for s in await agents.specs()}
    assert specs["cs"].file.name == "cs"
    assert specs["cs"].memory_dir == agents.data_dir / "agents/cs/memory"
    assert specs["cs"].user_md == agents.data_dir / "USER.md"
    assert host.swaps[-1] == ["cs", "main"]
    assert await host.agent_ids() == ["cs", "main"]
    soul = await agents.read_soul("cs")
    assert soul.body == "## 你是谁\n你是 relaydesk 的客服。\n"
    assert soul.frontmatter["machine"] == "开发机"
    assert soul.frontmatter["model"] == "deepseek-v4.1-flash"


ODD = (
    "---\r\n"
    "name:   Odd   # spaced, with a comment\r\n"
    "description: >\r\n"
    "  folded text\r\n"
    "  over lines\r\n"
    "color: teal\r\n"
    "tools: Read, Bash\r\n"
    "---\r\n"
    "Body line one.   \r\n"
    "\r\n"
    "Body line two with trailing spaces   \r\n"
)


async def test_header_edits_rewrite_only_their_line(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    await agents.create_agent("odd", name="x")
    await agents.write_soul("odd", ODD)

    await agents.set_header("odd", "model", "deepseek-v4.1-flash")
    added = ODD.replace("Bash\r\n", "Bash\r\nmodel: deepseek-v4.1-flash\r\n")
    assert (agents.agent_dir("odd") / "SOUL.md").read_bytes() == added.encode()

    await agents.set_header("odd", "model", "glm-5")
    changed = added.replace("model: deepseek-v4.1-flash", "model: glm-5")
    assert (agents.agent_dir("odd") / "SOUL.md").read_bytes() == changed.encode()

    await agents.set_header("odd", "color", "pink")
    recolored = changed.replace("color: teal", "color: pink")
    assert (agents.agent_dir("odd") / "SOUL.md").read_bytes() == recolored.encode()

    await agents.set_header("odd", "description", "plain now")
    redescribed = recolored.replace(
        "description: >\r\n  folded text\r\n  over lines\r\n", "description: plain now\r\n"
    )
    assert (agents.agent_dir("odd") / "SOUL.md").read_bytes() == redescribed.encode()

    info = await agents.get_agent("odd")
    assert (info.model, info.color, info.description) == ("glm-5", "pink", "plain now")
    assert git(agents, "log", "-1", "--format=%s") == "Set description in agents/odd/SOUL.md\n"


async def test_header_values_that_need_quoting_round_trip(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    for value in ("yes", "1.5", "#tag", "- dash", "[x]", "主 Bot"):
        await agents.set_header("main", "name", value)
        assert (await agents.get_agent("main")).name == value
    with pytest.raises(InvalidAgentFile):  # noeta: a name may not contain ':'
        await agents.set_header("main", "name", "a: b")
    await agents.set_header("main", "machine", None)
    assert "machine" not in (await agents.read_soul("main")).frontmatter
    with pytest.raises(ValueError):
        await agents.set_header("main", "color", "rainbow")
    with pytest.raises(ValueError):
        await agents.set_header("main", "plugins", "x")


async def test_invalid_soul_is_rejected_and_not_swapped(setup: tuple[Agents, SpyHost]) -> None:
    agents, host = setup
    path = agents.agent_dir("main") / "SOUL.md"
    before = path.read_bytes()
    commits = commit_count(agents)

    for broken in (
        "no frontmatter at all\n",
        "---\nname: [unclosed\n---\nbody\n",
        "---\nname: x\nmemory: nowhere\n---\nbody\n",
        "---\nname: a:b\n---\nbody\n",
    ):
        with pytest.raises(InvalidAgentFile):
            await agents.write_soul("main", broken)
        assert path.read_bytes() == before

    assert commit_count(agents) == commits
    assert host.swaps == []
    assert git(agents, "status", "--porcelain") == ""


async def test_history_diff_and_revert(setup: tuple[Agents, SpyHost]) -> None:
    agents, host = setup
    path = "agents/main/SOUL.md"
    original = (await agents.read_soul("main")).body
    await agents.write_soul_body("main", original + "- 第一条\n", author="main")
    second = await agents.write_soul_body("main", original + "- 第一条\n- 第二条\n", author=OWNER)
    assert second is not None

    history = await agents.history(path)
    assert [c.author for c in history] == [OWNER, "main", OWNER]
    assert [c.message for c in history][:2] == [f"Update {path}", f"Update {path}"]
    assert history[0].files == (path,)
    first_change = history[1]
    diff = await agents.diff(first_change.id, path)
    assert "+- 第一条" in diff
    assert [line for line in diff.splitlines() if line.startswith("-")] == [
        "--- a/agents/main/SOUL.md"
    ]

    swaps = len(host.swaps)
    reverted = await agents.revert(path, first_change.short_id)
    assert reverted is not None and reverted.message.startswith("Revert ")
    assert (await agents.read_soul("main")).body == original + "- 第二条\n"
    assert len(host.swaps) == swaps + 1

    with pytest.raises(RevertConflict):
        await agents.revert("USER.md", first_change.id)  # it did not change USER.md
    await agents.create_agent("fresh", name="Fresh")
    created = (await agents.history("agents/fresh/SOUL.md"))[0]
    with pytest.raises(InvalidAgentFile):  # undoing its creation would remove SOUL.md
        await agents.revert("agents/fresh/SOUL.md", created.id)
    assert (agents.agent_dir("fresh") / "SOUL.md").exists()
    with pytest.raises(KeyError):
        await agents.revert(path, "not-a-commit")


async def test_create_agent_takes_a_colour_and_refuses_a_taken_id(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, host = setup
    made = await agents.create_agent(
        "scribe", name=" 书记 ", description="记东西", color="pink", body="## 你是谁\n"
    )
    assert (made.name, made.color, made.description) == ("书记", "pink", "记东西")
    assert (await agents.read_soul("scribe")).body == "## 你是谁\n"
    assert host.swaps[-1] == ["main", "scribe"]
    commits = commit_count(agents)
    with pytest.raises(AgentExists):
        await agents.create_agent("scribe", name="again")
    with pytest.raises(ValueError, match="colour"):
        await agents.create_agent("other", name="x", color="mauve")
    with pytest.raises(ValueError, match="name"):
        await agents.create_agent("other", name="  ")
    assert commit_count(agents) == commits and not agents.agent_dir("other").exists()


async def test_an_id_is_made_of_words_not_of_a_number(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    ids = [agents.unused_id(name) for name in ("PR 周报", "每天 9 点汇总", "客服", "Top 10")]
    assert ids == ["pr", "bot", "bot", "top-10"]


async def test_revert_conflict_leaves_the_file(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    await agents.write_user_md("line\n")
    await agents.write_user_md("changed line\n")
    target = (await agents.history("USER.md"))[1]
    await agents.write_user_md("rewritten entirely\n")
    with pytest.raises(RevertConflict):
        await agents.revert("USER.md", target.id)
    assert await agents.read_user_md() == "rewritten entirely\n"


async def test_concurrent_writes_are_serialised(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    commits = commit_count(agents)
    writes = [
        agents.write_file(f"agents/main/memory/entry-{i}.md", f"entry {i}\n", author="main")
        for i in range(12)
    ]
    writes.append(agents.write_user_md("shared\n"))
    writes.append(agents.set_header("main", "model", "glm-5"))
    results = await asyncio.gather(*writes)

    assert all(r is not None for r in results)
    assert commit_count(agents) == commits + len(writes)
    for result in results:
        assert result is not None and len(result.files) == 1
    assert git(agents, "status", "--porcelain") == ""
    assert (await agents.get_agent("main")).model == "glm-5"


async def test_sync_commits_agent_edits_and_puts_back_a_broken_soul(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, host = setup
    await agents.create_agent("cs", name="客服")
    home = agents.agent_dir("main")
    (home / "memory" / "fact.md").write_text("a fact\n")
    soul_path = home / "SOUL.md"
    soul_path.write_text(soul_path.read_text() + "- 新规矩\n")
    cs_soul = agents.agent_dir("cs") / "SOUL.md"
    cs_before = cs_soul.read_text()
    cs_soul.write_text("broken, no frontmatter\n")
    swaps = len(host.swaps)

    result = await agents.sync("main")

    assert result.commit is not None and result.commit.author == "main"
    assert set(result.commit.files) == {"agents/main/memory/fact.md", "agents/main/SOUL.md"}
    assert [r.path for r in result.rejected] == ["agents/cs/SOUL.md"]
    assert cs_soul.read_text() == cs_before
    assert len(host.swaps) == swaps + 1
    assert git(agents, "status", "--porcelain") == ""
    assert (await agents.sync("main")).commit is None


async def test_files_folders_and_links_in_each_others_place_are_committed(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, _ = setup
    home = agents.agent_dir("main") / "skills"
    (home / "tea").mkdir(parents=True)
    (home / "tea" / "a.md").write_text("a")
    (home / "cup").write_text("b")
    assert (await agents.sync("main")).commit is not None

    (home / "tea" / "a.md").unlink()
    (home / "tea").rmdir()
    (home / "tea").symlink_to("other")
    (home / "cup").unlink()
    (home / "cup").mkdir()
    (home / "cup" / "a.md").write_text("in a folder")
    # Git adds no repository that has no commit.
    (home / "new").mkdir()
    git(agents, "init", "-q", str(home / "new"))
    (agents.data_dir / "USER.md").write_text("Staged by somebody else.\n")
    git(agents, "add", "USER.md")

    written = await agents.write_files({"agents/main/x.md": "x"}, message="x")
    assert written is not None and written.files == ("agents/main/x.md",)
    synced = (await agents.sync("main")).commit
    assert synced is not None and set(synced.files) == {
        "USER.md",
        *(f"agents/main/skills/{path}" for path in ("tea", "tea/a.md", "cup", "cup/a.md")),
    }
    assert (await agents.sync("main")).commit is None


async def test_a_name_is_no_pattern(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    memory = agents.agent_dir("main") / "memory"
    for name in ("怎么办?.md", "怎么办1.md"):
        (memory / name).write_text(name)
    await agents.sync("main")
    (memory / "怎么办?.md").unlink()
    commit = (await agents.sync("main")).commit
    assert commit is not None and commit.files == ("agents/main/memory/怎么办?.md",)


async def test_soul_naming_another_machine_is_rejected_and_the_last_good_stays(
    setup: tuple[Agents, SpyHost],
) -> None:
    agents, host = setup

    async def main_machine() -> set[str]:
        return {"m-1", "开发机"}

    agents.register_main_machine(main_machine)
    path = agents.agent_dir("main") / "SOUL.md"
    good = path.read_text()
    commits = commit_count(agents)

    with pytest.raises(InvalidAgentFile, match="machine: Mac 不是主机器"):
        await agents.set_header("main", "machine", "Mac")
    with pytest.raises(InvalidAgentFile, match="不是主机器"):
        await agents.write_soul("main", good.replace("---\n", "---\nmachine: Mac\n", 1))
    assert path.read_text() == good
    assert commit_count(agents) == commits
    assert host.swaps == []

    # The agent's own edit on disk is put back at the end of its turn.
    path.write_text(good.replace("---\n", "---\nmachine: Mac\n", 1))
    result = await agents.sync("main")
    assert [r.path for r in result.rejected] == ["agents/main/SOUL.md"]
    assert "不是主机器" in result.rejected[0].error
    assert path.read_text() == good

    # Naming the main machine (by id or name) stays valid.
    await agents.set_header("main", "machine", "开发机")
    assert (await agents.get_agent("main")).machine == "开发机"


async def test_paths_outside_agent_files_are_refused(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    for path in ("../secrets.json", "agents/main/../../x", "plugins/a.md", "agents/Main/x", "/etc"):
        with pytest.raises(ValueError):
            await agents.write_file(path, "x")
    with pytest.raises(ValueError):
        await agents.write_file("agents/main/x", "x", author="not an id")


async def test_file_tree_lists_the_agent_dir_and_user_md(setup: tuple[Agents, SpyHost]) -> None:
    agents, _ = setup
    await agents.write_file("agents/main/skills/notes/SKILL.md", "---\nname: notes\n---\n")
    tree = await agents.file_tree("main")
    assert [n.name for n in tree] == ["SOUL.md", "memory", "skills", "USER.md"]
    skills = next(n for n in tree if n.name == "skills")
    assert skills.children[0].children[0].path == "agents/main/skills/notes/SKILL.md"
    assert (await agents.get_agent("main")).skills == ("notes",)
    assert await agents.read_file("agents/main/skills/notes/SKILL.md") == "---\nname: notes\n---\n"
