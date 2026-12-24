"""Commands as they are typed, run over the real application."""

from __future__ import annotations

import shlex
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from prakta.commands import NOUNS, Client, Command, Here, Reply, read
from tests.server.api.conftest import world  # noqa: F401

Type = Callable[..., Awaitable[Reply]]


def find(noun: str, verb: str) -> Command:
    return next(c for c in NOUNS[noun].commands if c.verb == verb)


@pytest.fixture
def typed(world: dict[str, Any], tmp_path: Path) -> Type:  # noqa: F811
    """``await typed("task list --bot main")``: one line, without ``prakta``."""

    async def run(line: str | Sequence[str], *, conversation: str = "", stdin: str = "") -> Reply:
        noun, verb, *words = shlex.split(line) if isinstance(line, str) else line
        command = find(noun, verb)
        here = Here(lambda: Client(world["http"]), conversation=conversation, folder=tmp_path)
        here.read_input = lambda: stdin  # type: ignore[method-assign]
        return await command.run(here, **read(command, words, here.read_input))

    return run
