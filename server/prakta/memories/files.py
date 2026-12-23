# ruff: noqa: RUF001
"""Memory files as the runtime's memory plugin has Bots write them: one fact
per markdown file with frontmatter, and one line per file in ``MEMORY.md``."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import yaml
from noeta.toolkit import frontmatter

INDEX = "MEMORY.md"
#: What the ``description`` and the index line of a memory the owner wrote hold.
ABOUT_LENGTH = 120
_NAME_LENGTH = 48
_FILE = re.compile(r"[^/\\\x00-\x1f]{1,200}\.md")
_LINE = re.compile(
    r"^\s*[-*]\s*\[(?P<title>.*?)\]\((?P<file>[^)]+)\)\s*(?:[—–:-]+\s*(?P<hook>.*))?$"
)


@dataclasses.dataclass(frozen=True, slots=True)
class Memory:
    file: str
    title: str
    about: str
    kind: str
    folder: str
    #: The ``name`` or file of the memory it cannot be true together with.
    contradicts: str
    text: str
    head: dict[str, Any]
    updated_at: float

    @property
    def names(self) -> set[str]:
        name = str(self.head.get("name") or "")
        return {self.file, self.file.removesuffix(".md"), *({name} if name else ())}


def valid_file(file: str) -> bool:
    return bool(_FILE.fullmatch(file)) and file != INDEX and not file.startswith(".")


def read_all(directory: Path) -> list[Memory]:
    """Every memory in ``directory``, the latest changed first."""
    if not directory.is_dir():
        return []
    lines = index_lines(_text(directory / INDEX) or "")
    out = []
    for path in directory.iterdir():
        if valid_file(path.name) and path.is_file() and not path.is_symlink():
            text = _text(path)
            if text is not None:
                out.append(parse(path.name, text, path.stat().st_mtime, lines.get(path.name)))
    return sorted(out, key=lambda m: (-m.updated_at, m.file))


def parse(file: str, raw: str, updated_at: float, line: tuple[str, str] | None = None) -> Memory:
    head_text, body = frontmatter.split(raw)
    head = _mapping(head_text)
    metadata = head.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    title, hook = line or ("", "")
    about = _one_line(head.get("description")) or hook
    return Memory(
        file=file,
        title=title or about or _one_line(head.get("name")) or file.removesuffix(".md"),
        about=about,
        kind=_one_line(metadata.get("type")),
        folder=_one_line(metadata.get("folder")),
        contradicts=_one_line(metadata.get("contradicts")).strip("[]"),
        text=body.strip(),
        head=head,
        updated_at=updated_at,
    )


def render(head: dict[str, Any], text: str) -> str:
    dumped = yaml.safe_dump(head, allow_unicode=True, sort_keys=False, width=10_000)
    return f"---\n{dumped}---\n\n{text.strip()}\n"


def with_metadata(head: dict[str, Any], **values: str | None) -> dict[str, Any]:
    """``head`` with fields of its ``metadata`` set; an empty one is removed."""
    metadata = head.get("metadata")
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    for key, value in values.items():
        if value:
            metadata[key] = value
        else:
            metadata.pop(key, None)
    return {**head, "metadata": metadata}


def index_lines(index: str) -> dict[str, tuple[str, str]]:
    """File -> its title and hook."""
    out = {}
    for line in index.splitlines():
        match = _LINE.match(line)
        if match:
            out[match["file"].strip()] = (match["title"].strip(), (match["hook"] or "").strip())
    return out


def index_with(index: str, file: str, title: str, about: str) -> str:
    """``index`` with the line of ``file`` replaced, or added at its end."""
    title = title.replace("[", "(").replace("]", ")")
    new = f"- [{title}]({file})" + (f" — {about}" if about and about != title else "")
    lines = index.rstrip().splitlines()
    for at, line in enumerate(lines):
        match = _LINE.match(line)
        if match and match["file"].strip() == file:
            lines[at] = new
            break
    else:
        lines.append(new)
    return "\n".join(lines) + "\n"


def index_without(index: str, files: set[str]) -> str:
    kept = [
        line
        for line in index.splitlines()
        if not ((match := _LINE.match(line)) and match["file"].strip() in files)
    ]
    return "\n".join(kept).rstrip() + "\n" if kept else ""


def about_of(text: str) -> str:
    """One line saying what ``text`` says: its first line with words."""
    for line in text.splitlines():
        words = re.sub(r"[*_`]|\[\[|\]\]", "", line).strip().lstrip("#>- ").strip()
        if words:
            return words if len(words) <= ABOUT_LENGTH else words[: ABOUT_LENGTH - 1] + "…"
    return ""


def name_for(title: str, taken: set[str]) -> str:
    """A file name (without ``.md``) for a memory called ``title``."""
    slug = re.sub(r"[^\w]+", "-", title.casefold()).strip("-_")[:_NAME_LENGTH].strip("-_")
    base = name = slug or "memory"
    count = 1
    while f"{name}.md" in taken or f"{name}.md" == INDEX.casefold():
        count += 1
        name = f"{base}-{count}"
    return name


def matching_line(memory: Memory, words: list[str]) -> str | None:
    """The line of ``memory`` to show for a search, or ``None`` when some
    word is in none of its title, description and text."""
    everywhere = "\n".join((memory.title, memory.about, memory.folder, memory.text)).casefold()
    if not all(word in everywhere for word in words):
        return None
    for line in memory.text.splitlines():
        if any(word in line.casefold() for word in words):
            return about_of(line) or line.strip()
    return memory.about


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _mapping(text: str | None) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text or "")
    except yaml.YAMLError:
        # A Bot wrote it by hand: a colon in the description is the usual slip.
        pairs = {
            key.strip(): value.strip()
            for key, sep, value in (line.partition(":") for line in (text or "").splitlines())
            if sep and key.strip() and value.strip()
        }
        nested = {k: pairs.pop(k) for k in ("type", "folder", "contradicts") if k in pairs}
        data = {**pairs, "metadata": nested}
    return data if isinstance(data, dict) else {}


def _one_line(value: Any) -> str:
    return " ".join(str(value).split()) if value not in (None, "") else ""
