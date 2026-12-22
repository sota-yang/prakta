"""The error a request handler raises to answer with a protocol error."""

from __future__ import annotations

from typing import Any


class OpError(Exception):
    """Carries an ``ErrorCode`` from ``schemas/machine.yaml``."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_json(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = self.details
        return error
