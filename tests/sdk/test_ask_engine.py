"""Asking an engine one question: it answers, says nothing, or is not there."""

from __future__ import annotations

import sys
from pathlib import Path

from prakta_sdk import ask_engine
from prakta_sdk.testing import LocalMachine

ANSWERS = (
    'import sys\nsys.stdin.readline()\nprint("noise")\nprint(\'{"id": 1, "ok": true}\', flush=True)'
)
SILENT = "import time\ntime.sleep(60)"


async def test_only_an_answer_in_time_counts(tmp_path: Path) -> None:
    machine = LocalMachine(tmp_path / "spool", home=str(tmp_path))

    async def ask(*argv: str) -> object:
        return await ask_engine(machine, argv, [{"id": 1}], lambda m: m.get("id") == 1, timeout=2)

    assert await ask(sys.executable, "-c", ANSWERS) == {"id": 1, "ok": True}
    assert await ask(sys.executable, "-c", SILENT) is None
    assert await ask(sys.executable, "-c", "") is None
    assert await ask(str(tmp_path / "no-such-engine")) is None
