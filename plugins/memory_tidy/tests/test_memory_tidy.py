"""The memory tidy job sends one message through its context and writes nothing."""

from __future__ import annotations

import json
from importlib.metadata import entry_points, version
from pathlib import Path

import pytest

import prakta_sdk
from prakta_plugin_memory_tidy import MemoryTidy

MANIFEST = Path(__file__).resolve().parents[1] / ".noeta-plugin" / "plugin.json"
DEFAULT_PROMPT = json.loads(MANIFEST.read_text())["settings"][0]["default"]


async def test_run_asks_the_assistant_and_writes_nothing(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []

    async def messenger(text: str, agent_id: str) -> None:
        sent.append((text, agent_id))

    ctx = prakta_sdk.PluginContext(
        name="memory_tidy",
        settings={"prompt": DEFAULT_PROMPT},
        data_dir=str(tmp_path),
        messenger=messenger,
    )
    await MemoryTidy().run(ctx)

    assert sent == [(DEFAULT_PROMPT, "")]
    assert "USER.md" in DEFAULT_PROMPT
    # The job's conversation sees nothing else: the prompt reads the day's
    # conversations through the command the built-in skill teaches.
    assert "prakta-conversations" in DEFAULT_PROMPT
    assert '"${PRAKTA_CLI:-prakta}" conversations list --since 1d' in DEFAULT_PROMPT
    assert list(tmp_path.iterdir()) == []


async def test_an_empty_prompt_or_a_context_without_messaging_fails() -> None:
    with pytest.raises(ValueError, match="prompt setting is empty"):
        await MemoryTidy().run(
            prakta_sdk.PluginContext(name="memory_tidy", settings={"prompt": " "})
        )
    ctx = prakta_sdk.PluginContext(name="memory_tidy", settings={"prompt": "tidy"})
    with pytest.raises(RuntimeError, match="only a scheduled job's context"):
        await MemoryTidy().run(ctx)


def test_entry_point_default_schedule_and_manifest() -> None:
    (entry,) = entry_points(group=prakta_sdk.ENTRY_JOBS, name="tidy")
    assert entry.load() is MemoryTidy
    assert MemoryTidy.default_schedule == "0 4 * * *"
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "memory_tidy"
    assert manifest["version"] == version("prakta-plugin-memory-tidy")
    assert manifest["api"] == prakta_sdk.API
