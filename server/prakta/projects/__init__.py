"""Public surface of the ``projects`` block."""

from .errors import ProjectError
from .facade import Projects

__all__ = ["ProjectError", "Projects"]
