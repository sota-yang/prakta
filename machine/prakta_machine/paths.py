"""Where the daemon keeps its state; everything hangs off ``~/.prakta``."""

from __future__ import annotations

import os
from pathlib import Path

from prakta_machine.errors import OpError


def state_root() -> Path:
    return Path.home() / ".prakta"


def credentials_path() -> Path:
    return state_root() / "machine" / "credentials.json"


def runs_dir() -> Path:
    return state_root() / "runs"


def resolve(path: str) -> Path:
    """A request path on this machine: ``~`` expanded, must be absolute."""
    resolved = Path(os.path.expanduser(path))
    if not resolved.is_absolute():
        raise OpError("bad_request", f"path must be absolute: {path}")
    return resolved
