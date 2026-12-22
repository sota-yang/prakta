"""The error the projects block raises for a request it refuses."""

from __future__ import annotations

from typing import Any


class ProjectError(Exception):
    """``code`` is one of ``not_found``, ``conflict``, ``invalid``, ``dirty``,
    ``busy`` (a worker still runs in the branch), ``clean`` (nothing to
    commit or open a PR for), ``merge_refused`` (GitHub would not merge),
    ``git_failed``; ``details`` carries e.g. the dirty files per side."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
