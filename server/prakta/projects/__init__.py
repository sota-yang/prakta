"""Public surface of the ``projects`` block."""

from .errors import ProjectError
from .facade import Projects
from .notes import read_notes

__all__ = ["ProjectError", "Projects", "read_notes"]
