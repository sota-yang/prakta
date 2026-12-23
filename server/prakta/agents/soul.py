"""Reading ``SOUL.md`` with noeta's parser and editing single header lines.

A header edit rewrites one frontmatter line (or adds it) and leaves every
other byte of the file as it was.
"""

from __future__ import annotations

import dataclasses
import json
import re
from typing import Any

from noeta import parse_agent_file
from noeta.agents.agent_files import AgentFile, AgentFileError

from .values import InvalidAgentFile

#: Agent colours in palette order (the prototype's eight).
PALETTE = ("olive", "teal", "cyan", "blue", "indigo", "violet", "magenta", "pink")

#: Frontmatter lines Prakta edits on its own.
HEADER_KEYS = ("name", "description", "model", "effort", "machine", "color", "icon")

_BOM = "﻿"
_OPEN = re.compile(r"---[ \t]*\r?\n")
_CLOSE = re.compile(r"^---[ \t]*\r?$", re.M)
_YAML_WORDS = frozenset({"true", "false", "yes", "no", "on", "off", "null", "~", "y", "n"})
_INDICATORS = set("-?:,[]{}#&*!|>'\"%@`")


@dataclasses.dataclass(frozen=True, slots=True)
class Parsed:
    """A parsed ``SOUL.md``: noeta's agent file (named by the agent id) and
    the display name the file gives."""

    file: AgentFile
    display_name: str


def parse(text: str, agent_id: str, source: str) -> Parsed:
    """Parse with noeta's agent-file reader; the noeta agent name is the
    directory id, the frontmatter ``name`` the display name."""
    try:
        parsed = parse_agent_file(text, source=source, default_name=agent_id)
    except AgentFileError as exc:
        raise InvalidAgentFile(str(exc)) from None
    return Parsed(file=dataclasses.replace(parsed, name=agent_id), display_name=parsed.name)


def mcp_server_names(value: Any) -> tuple[str, ...]:
    names: list[str] = []
    for item in value if isinstance(value, list) else ():
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            names.extend(str(k) for k in item)
    return tuple(names)


def _bounds(text: str) -> tuple[int, int, int] | None:
    """``(head start, head end, body start)`` offsets: the frontmatter lines
    run from head start to head end (the closing line's start)."""
    skip = len(_BOM) if text.startswith(_BOM) else 0
    opening = _OPEN.match(text, skip)
    if opening is None:
        return None
    closing = _CLOSE.search(text, opening.end())
    if closing is None:
        return None
    body = closing.end() + (1 if text.startswith("\n", closing.end()) else 0)
    return opening.end(), closing.start(), body


def split(text: str) -> tuple[str, str]:
    """``(frontmatter text, body)``, both as written."""
    bounds = _bounds(text)
    if bounds is None:
        return "", text
    start, end, body = bounds
    return text[start:end], text[body:]


def replace_body(text: str, body: str) -> str:
    """``text`` with everything after the frontmatter replaced by ``body``."""
    bounds = _bounds(text)
    if bounds is None:
        raise InvalidAgentFile("SOUL.md has no frontmatter")
    head_end = bounds[2]
    closing = text[bounds[1] : head_end]
    if not closing.endswith("\n"):
        closing += "\r\n" if closing.endswith("\r") else "\n"
    return text[: bounds[1]] + closing + body


def _scalar(value: str) -> str:
    """``value`` as a YAML scalar: plain when that reads back as the same
    string, else double-quoted."""
    plain = (
        value
        and value == value.strip()
        and value[0] not in _INDICATORS
        and "\n" not in value
        and ": " not in value
        and " #" not in value
        and not value.endswith(":")
        and value.lower() not in _YAML_WORDS
    )
    if plain:
        try:
            float(value)
        except ValueError:
            return value
    return json.dumps(value, ensure_ascii=False)


def set_header(text: str, key: str, value: str | None) -> str:
    """``text`` with the top-level frontmatter line ``key`` set to ``value``
    (added before the closing ``---`` when absent; removed for ``None``).
    Nothing else changes."""
    bounds = _bounds(text)
    if bounds is None:
        raise InvalidAgentFile("SOUL.md has no frontmatter")
    start, end, _ = bounds
    lines = text[start:end].splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text[:end] else "\n"
    pattern = re.compile(rf"{re.escape(key)}[ \t]*:")
    at = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
    if at is None:
        if value is None:
            return text
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += newline
        lines.append(f"{key}: {_scalar(value)}{newline}")
    else:
        stop = at + 1
        # A value continued on indented lines belongs to the line replaced.
        while stop < len(lines) and lines[stop][:1] in (" ", "\t"):
            stop += 1
        old = lines[at]
        ending = old[len(old.rstrip("\r\n")) :] or newline
        lines[at:stop] = [] if value is None else [f"{key}: {_scalar(value)}{ending}"]
    return text[:start] + "".join(lines) + text[end:]


def header_value(parsed: Parsed, key: str) -> Any:
    """What the parsed file says for one of :data:`HEADER_KEYS`."""
    if key == "name":
        return parsed.display_name
    if key == "description":
        return parsed.file.description or None
    if key == "model":
        return parsed.file.model
    if key == "effort":
        return parsed.file.effort
    return parsed.file.extra.get(key)


def frontmatter(parsed: Parsed) -> dict[str, Any]:
    """The fields of a parsed file, as written."""
    out: dict[str, Any] = {"name": parsed.display_name}
    if parsed.file.description:
        out["description"] = parsed.file.description
    if parsed.file.model:
        out["model"] = parsed.file.model
    if parsed.file.effort:
        out["effort"] = parsed.file.effort
    out.update(parsed.file.extra)
    return out
