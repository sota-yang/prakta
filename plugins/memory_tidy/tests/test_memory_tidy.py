"""The memory tidy job sends messages through its context and writes no Bot's files."""

from __future__ import annotations

import json
import time
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import Any

import pytest

import prakta_sdk
from prakta_plugin_memory_tidy import MemoryTidy, check

MANIFEST = Path(__file__).resolve().parents[1] / ".noeta-plugin" / "plugin.json"
DEFAULTS = {s["key"]: s["default"] for s in json.loads(MANIFEST.read_text())["settings"]}
DAY, MEMORIES = DEFAULTS["prompt"], DEFAULTS["memory_prompt"]


class Bots:
    """The Bots a run sees and what it sent them."""

    def __init__(self, data_dir: Path, *bots: prakta_sdk.BotInfo) -> None:
        self.data_dir = data_dir
        self.bots = list(bots)
        self.sent: list[tuple[str, str]] = []

    async def run(self, **settings: str) -> list[tuple[str, str]]:
        async def messenger(text: str, agent_id: str) -> None:
            self.sent.append((text, agent_id))

        async def bot_list() -> list[prakta_sdk.BotInfo]:
            return self.bots

        self.sent = []
        ctx = prakta_sdk.PluginContext(
            name="memory_tidy",
            settings={**DEFAULTS, **settings},
            data_dir=str(self.data_dir),
            messenger=messenger,
            bot_list=bot_list,
        )
        await MemoryTidy().run(ctx)
        return self.sent


def bot(name: str, memories: int, changed_ago: float = 60, *, main: bool = False) -> Any:
    return prakta_sdk.BotInfo(
        id=name,
        name=name,
        main=main,
        memories=memories,
        memories_changed_at=time.time() - changed_ago,
    )


async def test_each_bot_tidies_its_own_and_the_main_one_reads_the_day(tmp_path: Path) -> None:
    bots = Bots(tmp_path, bot("main", 5, main=True), bot("cs", 3), bot("new", 1), bot("idle", 0))
    assert await bots.run() == [(f"{DAY}\n\n{MEMORIES}", "main"), (MEMORIES, "cs")]
    # Nothing new in its memories: only the day's conversations are left to do.
    assert await bots.run() == [(DAY, "main")]
    bots.bots[1] = bot("cs", 4, changed_ago=-60)
    assert await bots.run() == [(DAY, "main"), (MEMORIES, "cs")]


async def test_what_the_prompts_rely_on() -> None:
    # The job's conversation sees nothing else: the prompt has the Bot read the
    # day's conversations through the command the built-in skill teaches.
    assert "USER.md" in DAY and "prakta-conversations" in DAY
    assert '"${PRAKTA_CLI:-prakta}" conversations list --since 1d' in DAY
    # The fields the memory page reads.
    assert "`folder`" in MEMORIES and "`contradicts: <" in MEMORIES


async def test_emptied_prompts_ask_nothing(tmp_path: Path) -> None:
    bots = Bots(tmp_path, bot("main", 5, main=True), bot("cs", 3))
    assert await bots.run(prompt=" ") == [(MEMORIES, "main"), (MEMORIES, "cs")]
    assert await bots.run(memory_prompt="") == [(DAY, "main")]
    with pytest.raises(ValueError, match="settings are empty"):
        await bots.run(prompt="", memory_prompt="")
    ctx = prakta_sdk.PluginContext(name="memory_tidy", settings=DEFAULTS, data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="cannot list Bots"):
        await MemoryTidy().run(ctx)


def test_entry_point_default_schedule_and_manifest() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_JOBS, name="tidy")
    assert entry.load() is MemoryTidy
    assert MemoryTidy.default_schedule == "0 4 * * *"
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "memory_tidy"
    assert manifest["version"] == version("prakta-plugin-memory-tidy")
    assert manifest["api"] == prakta_sdk.API


async def test_check_has_nothing_to_ask_for() -> None:
    assert (await check(prakta_sdk.PluginContext(name="memory_tidy"))).ok
