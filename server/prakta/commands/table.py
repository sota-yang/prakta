"""What a command is.

A command is a noun, a verb, what it takes and one function written against
the HTTP API. The command line's parser and help and the Bots' tools are made
from it, so what a thing is called and takes is written once.
"""

from __future__ import annotations

import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from .client import Client


class CommandError(Exception):
    """Something the one who gave the command must mend; its text is shown as it is."""


@dataclass(frozen=True, slots=True)
class Param:
    """One thing a command takes. The function gets it under ``name`` when it
    was given, and only then: its default is the function's."""

    name: str
    help: str
    type: type = str
    required: bool = False
    #: Written without its name on the command line, in the order of the table.
    bare: bool = False
    many: bool = False
    choices: tuple[str, ...] = ()
    #: What stands for the value in the help.
    shown: str = ""
    #: The command line takes the text from a file too (``--<name>-file``).
    from_file: bool = False
    #: A yes or no written ``--on`` or ``--off``.
    on_off: bool = False
    #: Offered on the command line only.
    typed_only: bool = False

    @property
    def option(self) -> str:
        return "--" + self.name.replace("_", "-")


@dataclass(frozen=True, slots=True)
class Reply:
    """What a command gives back: ``text`` to read, ``data`` for ``--json``."""

    text: str
    data: Any = None


@dataclass
class Here:
    """Where a command runs."""

    connect: Callable[[], Client]
    #: The conversation whose Bot (or the Worker session which) gives it.
    conversation: str = ""
    folder: Path = field(default_factory=Path.cwd)

    @cached_property
    def api(self) -> Client:
        return self.connect()

    def path(self, given: str) -> Path:
        return self.folder / Path(given).expanduser()

    def read_input(self) -> str:
        return sys.stdin.read()


@dataclass(frozen=True, slots=True)
class Command:
    noun: str
    verb: str
    summary: str
    run: Callable[..., Awaitable[Reply]]
    params: tuple[Param, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.noun} {self.verb}"

    def usage(self) -> str:
        """Its line in the help, without ``prakta``."""
        parts = [self.name]
        for param in self.params:
            value = param.shown or param.name.upper()
            if param.choices:
                value = "|".join(param.choices)
            if param.bare:
                part = value + (" …" if param.many else "")
            elif param.on_off:
                part = "--on|--off"
            elif param.type is bool:
                part = param.option
            else:
                part = f"{param.option} {value}"
            parts.append(part if param.required else f"[{part}]")
        return " ".join(parts)


@dataclass(frozen=True, slots=True)
class Noun:
    name: str
    #: What the owner calls it, and anything one has to know about its ids.
    about: str
    commands: tuple[Command, ...]
