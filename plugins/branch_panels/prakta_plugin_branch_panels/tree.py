"""Marking what a branch changed and building the FileTree nodes."""

from __future__ import annotations

from typing import Any, Literal

import prakta_sdk

Mark = Literal["new", "modified", "deleted", ""]


def _mark(status: str) -> Mark:
    if status.startswith("A"):
        return "new"
    if status.startswith("D"):
        return "deleted"
    return "modified"


def parse_name_status(text: str) -> dict[str, Mark]:
    """Path -> mark from ``git diff --name-status -z``; a rename or copy
    marks its new path."""
    marks: dict[str, Mark] = {}
    entries = text.split("\0")
    i = 0
    while i < len(entries):
        status = entries[i]
        if not status:
            i += 1
            continue
        if status[0] in "RC":
            marks[entries[i + 2]] = "modified"
            i += 3
        else:
            marks[entries[i + 1]] = _mark(status)
            i += 2
    return marks


def build_tree(paths: dict[str, Mark] | dict[str, str]) -> tuple[prakta_sdk.FileNode, ...]:
    """Nested nodes for ``path -> mark``: directories first, then files,
    each sorted by name ignoring case."""
    root: dict[str, Any] = {}
    for path, mark in paths.items():
        parts = path.split("/")
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = mark

    def nodes(tree: dict[str, Any], prefix: str) -> tuple[prakta_sdk.FileNode, ...]:
        dirs = sorted((n for n, v in tree.items() if isinstance(v, dict)), key=str.lower)
        files = sorted((n for n, v in tree.items() if not isinstance(v, dict)), key=str.lower)
        return tuple(
            prakta_sdk.FileNode(
                name=name,
                path=f"{prefix}{name}",
                is_dir=True,
                children=nodes(tree[name], f"{prefix}{name}/"),
            )
            for name in dirs
        ) + tuple(
            prakta_sdk.FileNode(name=name, path=f"{prefix}{name}", mark=tree[name])
            for name in files
        )

    return nodes(root, "")
