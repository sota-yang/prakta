"""Reading ``git diff`` output into Diff shape files."""

from __future__ import annotations

from dataclasses import dataclass, field

import prakta_sdk


@dataclass
class _File:
    header: str
    path: str = ""
    old_path: str = ""
    minus: str = ""
    plus: str = ""
    additions: int = 0
    deletions: int = 0
    patch: list[str] = field(default_factory=list)

    def shape(self, max_lines: int) -> prakta_sdk.DiffFile:
        path = self.path or _strip(self.plus) or _strip(self.minus) or _header_path(self.header)
        old = self.old_path
        if not old and self.minus and _strip(self.minus) not in ("", path):
            old = _strip(self.minus)
        lines = self.patch
        if len(lines) > max_lines:
            lines = [*lines[:max_lines], f"… {len(self.patch) - max_lines} more lines"]
        return prakta_sdk.DiffFile(
            path=path,
            old_path=old,
            additions=self.additions,
            deletions=self.deletions,
            patch="\n".join(lines),
        )


def _strip(side: str) -> str:
    """``a/x`` or ``b/x`` -> ``x``; ``/dev/null`` -> ``""``."""
    if side == "/dev/null":
        return ""
    return side[2:] if side[:2] in ("a/", "b/") else side


def _header_path(header: str) -> str:
    # "diff --git a/<path> b/<path>": the b side, for header-only changes.
    _, _, b_side = header.rpartition(" b/")
    return b_side


def parse_diff(text: str, max_lines: int = 2000) -> list[prakta_sdk.DiffFile]:
    """One :class:`prakta_sdk.DiffFile` per file in a unified git diff; each
    patch starts at its first hunk and is cut after ``max_lines`` lines."""
    files: list[_File] = []
    current: _File | None = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            current = _File(header=line)
            files.append(current)
            continue
        if current is None:
            continue
        if not current.patch:
            if line.startswith("rename from "):
                current.old_path = line.removeprefix("rename from ")
            elif line.startswith("rename to "):
                current.path = line.removeprefix("rename to ")
            elif line.startswith("--- "):
                current.minus = line[4:].rstrip("\t")
            elif line.startswith("+++ "):
                current.plus = line[4:].rstrip("\t")
            elif line.startswith("@@"):
                current.patch.append(line)
            continue
        current.patch.append(line)
        if line.startswith("+"):
            current.additions += 1
        elif line.startswith("-"):
            current.deletions += 1
    return [f.shape(max_lines) for f in files]
