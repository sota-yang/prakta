"""Test helpers for worker plugins.

* :class:`LocalMachine` implements :class:`prakta_sdk.Machine` with real
  local subprocesses (own process group, output spooled with line numbers).
* :func:`replay_command` is the argv of a fake engine CLI replaying a
  recorded wire transcript; :func:`transcript` locates the recordings that
  ship with the SDK (Claude Code, noeta and ``codex app-server``, trimmed and
  redacted).
"""

from __future__ import annotations

import sys
from importlib import resources
from pathlib import Path

from .local import LocalMachine, LocalProcess


def transcript(name: str) -> Path:
    """Path of a bundled transcript, e.g. ``transcript("cc-read-edit")``."""
    path = Path(str(resources.files(__package__) / "transcripts" / f"{name}.wire.jsonl"))
    if not path.exists():
        raise FileNotFoundError(f"no bundled transcript {name!r}")
    return path


def replay_command(path: str | Path) -> list[str]:
    """The command of a fake CLI that replays ``path`` (engine flags may be
    appended; they are ignored except the session id)."""
    return [sys.executable, "-m", "prakta_sdk.testing.replay", str(path)]


__all__ = ["LocalMachine", "LocalProcess", "replay_command", "transcript"]
