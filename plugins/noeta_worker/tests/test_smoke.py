"""Smoke test against the ``noeta`` on PATH (``pytest -m real_cli``); no
model call."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from prakta_plugin_noeta_worker import NoetaWorker
from prakta_sdk.testing import LocalMachine

pytestmark = [
    pytest.mark.real_cli,
    pytest.mark.skipif(shutil.which("noeta") is None, reason="noeta is not on PATH"),
]


async def test_check_real_noeta(tmp_path: Path) -> None:
    machine = LocalMachine(tmp_path / "spool", home=os.path.expanduser("~"))
    result = await NoetaWorker().check(machine)
    assert result.installed and result.version
