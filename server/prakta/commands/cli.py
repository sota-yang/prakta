"""The command line made from the table: parser, help and what is printed."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from prakta.config import CONVERSATION_ENV

from .automations import AUTOMATIONS, CHANNELS
from .bots import BOTS, MODELS, SKILLS
from .client import ApiError, Client
from .outputs import OUTPUTS
from .plugins import PLUGINS
from .projects import BRANCHES, MACHINES, PROJECTS
from .table import Command, CommandError, Here, Noun, Param
from .talks import ASKS, CONVERSATIONS
from .tasks import TASKS
from .workers import WORKERS

NOUNS: dict[str, Noun] = {
    noun.name: noun
    for noun in (
        TASKS,
        WORKERS,
        PROJECTS,
        BRANCHES,
        OUTPUTS,
        ASKS,
        CONVERSATIONS,
        BOTS,
        SKILLS,
        MODELS,
        PLUGINS,
        AUTOMATIONS,
        CHANNELS,
        MACHINES,
    )
}
HELP = ("-h", "--help", "help")
#: What every command takes.
COMMON = ("--json",)
WIDTH = 96


class UsageError(Exception):
    """The line cannot be read as a command."""


class HelpWanted(Exception):
    """The line asks what the command takes."""


# -- help ---------------------------------------------------------------------------


def overview() -> str:
    """Every noun with its verbs, on one page."""
    said = [
        "usage: prakta <noun> <verb> …",
        "",
        "`prakta <noun>` says what each of its commands takes. --json prints data.",
        "",
    ]
    wide = max(map(len, NOUNS)) + 2
    for noun in NOUNS.values():
        said.append(f"{noun.name:<{wide}}{noun.about}")
        said.append(f"{'':<{wide}}{'  '.join(command.verb for command in noun.commands)}")
    return "\n".join(said)


def noun_page(noun: Noun) -> str:
    return "\n\n".join([f"{noun.name}: {noun.about}", *map(command_help, noun.commands)])


def command_help(command: Command) -> str:
    said = [f"prakta {command.usage()}", f"    {command.summary}"]
    options = [(_shown(param), _told(param)) for param in command.params]
    wide = max((len(name) for name, _ in options), default=0) + 2
    for name, told in options:
        first, *more = textwrap.wrap(told, WIDTH - wide - 4) or [""]
        said.append(f"    {name:<{wide}}{first}".rstrip())
        said += [f"    {'':<{wide}}{line}" for line in more]
    return "\n".join(said)


def _shown(param: Param) -> str:
    if param.bare:
        return param.shown or param.name.upper()
    return "--on, --off" if param.on_off else param.option


def _told(param: Param) -> str:
    file = f" Or {param.option}-file FILE, - for stdin." if param.from_file else ""
    return param.help + file


# -- reading a line ------------------------------------------------------------------


def read(
    command: Command,
    words: Sequence[str],
    read_input: Callable[[], str],
    common: set[str] | None = None,
) -> dict[str, Any]:
    """What ``words`` give the command's function; ``common`` gets those of
    :data:`COMMON` among them. Raises :class:`HelpWanted`."""
    options = {param.option: param for param in command.params if not (param.bare or param.on_off)}
    files = {f"{param.option}-file": param for param in command.params if param.from_file}
    switches = {
        name: (param, name == "--on")
        for param in command.params
        if param.on_off
        for name in ("--on", "--off")
    }
    known = [*options, *files, *switches]
    given: dict[str, Any] = {}
    bare: list[str] = []
    rest = list(words)

    def put(param: Param, value: Any) -> None:
        if param.many:
            given.setdefault(param.name, []).append(value)
        elif param.name in given:
            raise UsageError(f"{_shown(param)} is there twice")
        else:
            given[param.name] = value

    while rest:
        word = rest.pop(0)
        if word == "--":
            bare += rest
            break
        if word in HELP[:2]:
            raise HelpWanted
        if word in COMMON:
            if common is not None:
                common.add(word)
            continue
        if not word.startswith("--"):
            if word.startswith("-") and word != "-":
                raise UsageError(f"no option {word}{_which(known)}")
            bare.append(word)
            continue
        name, equals, value = word.partition("=")
        if name in switches or (name in options and options[name].type is bool):
            if equals:
                raise UsageError(f"{name} takes no value")
            param, value_of = switches.get(name) or (options[name], True)
            put(param, value_of)
            continue
        param = options.get(name) or files.get(name)
        if param is None:
            raise UsageError(f"no option {name}{_which(known)}")
        if not equals:
            if not rest or rest[0].partition("=")[0] in (*known, *COMMON, "--help"):
                raise UsageError(f"{name} needs a value")
            value = rest.pop(0)
        if name in files:
            value = _file(value, read_input)
        put(param, _value(param, value))
    for param in (param for param in command.params if param.bare):
        if param.many and bare:
            given[param.name], bare = [_value(param, word) for word in bare], []
        elif bare:
            given[param.name] = _value(param, bare.pop(0))
    if bare:
        raise UsageError(f"{bare[0]!r} is too much; put a text with spaces in quotes")
    if missing := [_shown(p) for p in command.params if p.required and p.name not in given]:
        raise UsageError(f"it needs {' and '.join(missing)}")
    return given


def _which(known: Sequence[str]) -> str:
    return f"; there are: {', '.join(known)}" if known else ""


def _value(param: Param, text: str) -> Any:
    if param.choices and text not in param.choices:
        raise UsageError(f"{_shown(param)} is one of {', '.join(param.choices)}, not {text!r}")
    try:
        return param.type(text)
    except ValueError:
        raise UsageError(f"{_shown(param)} takes a number, not {text!r}") from None


def _file(name: str, read_input: Callable[[], str]) -> str:
    if name == "-":
        return read_input()
    try:
        return Path(name).expanduser().read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise UsageError(f"cannot read {name}: {exc}") from None


# -- running it ----------------------------------------------------------------------


def run(words: Sequence[str]) -> int:
    """Run one line that begins with a noun; its exit code."""
    noun = NOUNS[words[0]]
    if len(words) == 1 or words[1] in HELP:
        print(noun_page(noun))
        return 0
    command = next((c for c in noun.commands if c.verb == words[1]), None)
    if command is None:
        verbs = ", ".join(c.verb for c in noun.commands)
        return _refuse(f"{noun.name} has no {words[1]!r}; there are: {verbs}", 2)
    common: set[str] = set()
    here = Here(Client.from_env, conversation=os.environ.get(CONVERSATION_ENV, ""))
    try:
        given = read(command, words[2:], here.read_input, common)
    except HelpWanted:
        print(command_help(command))
        return 0
    except UsageError as exc:
        return _refuse(f"{exc}\nusage: prakta {command.usage()}", 2)
    try:
        reply = asyncio.run(_run(command, here, given))
    except (ApiError, CommandError) as exc:
        return _refuse(str(exc), 1)
    try:
        if "--json" in common:
            print(json.dumps(reply.data, ensure_ascii=False, indent=2))
        else:
            print(reply.text)
        sys.stdout.flush()
    except BrokenPipeError:  # a reader such as `head` had enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0


async def _run(command: Command, here: Here, given: dict[str, Any]) -> Any:
    try:
        return await command.run(here, **given)
    finally:
        if "api" in vars(here):
            await here.api.close()


def unknown(word: str, others: Sequence[str]) -> int:
    return _refuse(f"no command {word!r}; there are: {', '.join([*NOUNS, *others])}", 2)


def _refuse(text: str, code: int) -> int:
    print(f"prakta: {text}", file=sys.stderr)
    return code
