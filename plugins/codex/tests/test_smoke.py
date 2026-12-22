"""Smoke test against the installed ``codex`` (``pytest -m real_cli``); no
model call."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from prakta_plugin_codex import CodexWorker
from prakta_sdk.testing import LocalMachine

pytestmark = [
    pytest.mark.real_cli,
    pytest.mark.skipif(shutil.which("codex") is None, reason="codex is not installed"),
]


async def test_check_real_codex(tmp_path: Path) -> None:
    machine = LocalMachine(tmp_path / "spool", home=os.path.expanduser("~"))
    result = await CodexWorker().check(machine)
    assert result.installed and result.version
