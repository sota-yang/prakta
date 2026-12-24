"""Every ``prakta …`` command a skill, a prompt, a guide or a doc names is
there and takes what it is written with."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from prakta import cli
from prakta.commands import NOUNS

ROOT = Path(__file__).parents[3]
#: Specs tell of their own time.
FILES = [
    file
    for pattern in (
        "*.md",
        "docs/*.md",
        "docs/adr/*.md",
        "scripts/*",
        "server/prakta/**/*.md",
        "server/prakta/**/*.py",
        "sdk/**/*.py",
        "plugins/**/*.md",
        "plugins/*/prakta_plugin_*/**/*.py",
        "plugins/*/.noeta-plugin/plugin.json",
        "web/shell/src/**/*.tsx",
    )
    for file in sorted(ROOT.glob(pattern))
    if file.is_file() and not {"node_modules", ".venv", "tests"} & set(file.parts)
]
#: From ``prakta`` to the end of the code it stands in.
_NAMED = re.compile(
    r"(?:(?:`|^\s*(?:\$ )?|(?:[;|]|&&|nohup) )prakta|\"\$PRAKTA_CLI\"|\{cli\})"
    r" +([a-z][^`\n\"|;&]*)",
    re.MULTILINE,
)
_OPTION = re.compile(r"--([a-z][a-z-]+)")


def wrong(line: str) -> str:
    """What is wrong with ``line``, which came after ``prakta``."""
    noun, *rest = line.split()
    if noun in cli.SERVER or noun == "help":
        return ""
    if noun not in NOUNS:
        return f"no {noun!r}"
    verb = next(iter(rest), "")
    verbs = {command.verb: command for command in NOUNS[noun].commands}
    if not re.fullmatch("[a-z]+", verb):
        return "" if not verb or verb.startswith("<") else f"no verb in {line!r}"
    if verb not in verbs:
        return f"{noun} has no {verb!r}"
    before = line.partition(" -- ")[0]
    takes = {"json", "help"}
    for param in verbs[verb].params:
        takes |= {"on", "off"} if param.on_off else {param.name.replace("_", "-")}
        takes |= {f"{param.name}-file"} if param.from_file else set()
    missing = [option for option in _OPTION.findall(before) if option not in takes]
    return f"{noun} {verb} takes no --{missing[0]}" if missing else ""


def test_what_the_check_sees() -> None:
    said = 'run `prakta task show ID` or\nprakta bot list\nas `"$PRAKTA_CLI" output add x`'
    assert _NAMED.findall(said) == ["task show ID", "bot list", "output add x"]
    chained = "cat f | prakta bot list; prakta task list && prakta ask list"
    assert [found.strip() for found in _NAMED.findall(chained)] == [
        "bot list",
        "task list",
        "ask list",
    ]
    assert wrong("agent list") == "no 'agent'"
    assert wrong("task tell x") == "task has no 'tell'"
    assert wrong("worker send w-1 --prompt x") == "worker send takes no --prompt"
    assert wrong("plugin run <id> -- tool --login") == wrong("serve --port 1") == ""
    assert len(FILES) > 100


@pytest.mark.parametrize("file", FILES, ids=lambda f: str(f.relative_to(ROOT)))
def test_the_commands_named_in(file: Path) -> None:
    text = file.read_text("utf-8")
    found = [f"prakta {line}: {said}" for line in _NAMED.findall(text) if (said := wrong(line))]
    assert not found
