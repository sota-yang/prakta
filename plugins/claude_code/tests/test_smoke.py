"""Smoke tests against the installed ``claude`` (``pytest -m real_cli``).

Excluded from check: they need Claude Code installed and logged in (the
login of the worker config dir, or ``CLAUDE_CODE_OAUTH_TOKEN`` /
``ANTHROPIC_API_KEY`` in the environment), and the run makes one small
model call.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from prakta_plugin_claude_code import ClaudeCodeWorker
from prakta_sdk import Ended, PluginContext
from prakta_sdk.testing import LocalMachine

pytestmark = [
    pytest.mark.real_cli,
    pytest.mark.skipif(shutil.which("claude") is None, reason="claude is not installed"),
]


class EnvSecrets:
    async def get(self, key: str) -> str:
        return os.environ.get(key, "")

    async def require(self, key: str) -> str:
        return os.environ[key]


def machine(tmp_path: Path) -> LocalMachine:
    return LocalMachine(tmp_path / "spool", home=os.path.expanduser("~"))


async def test_check_real_claude(tmp_path: Path) -> None:
    worker = ClaudeCodeWorker(PluginContext(name="claude_code", secrets=EnvSecrets()))
    result = await worker.check(machine(tmp_path))
    assert result.installed and result.version


async def test_real_run_replies(tmp_path: Path) -> None:
    worker = ClaudeCodeWorker(PluginContext(name="claude_code", secrets=EnvSecrets()))
    run = await worker.start(
        machine(tmp_path),
        str(tmp_path),
        "Reply with exactly: ok",
        model="haiku",
        effort=None,
        read_only=True,
    )
    events = [item.event async for item in run.stream()]
    ended = events[-1]
    assert isinstance(ended, Ended)
    assert ended.failure is None, ended.message
    assert "ok" in ended.final_text.lower()
