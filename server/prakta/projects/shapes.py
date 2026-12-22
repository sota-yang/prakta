"""Pure conversions from git output to the shell's shapes (``schemas/api.yaml``)."""

from __future__ import annotations

import posixpath
import re
from typing import Any

#: ChangeStat shows removals with U+2212, not a hyphen.
MINUS = "\u2212"
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_NAME_STATUS = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "T": "modified"}
LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".json": "json",
    ".md": "markdown",
    ".markdown": "markdown",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".go": "go",
    ".rs": "rust",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".sql": "sql",
    ".proto": "protobuf",
    ".graphql": "graphql",
    ".gql": "graphql",
    ".dockerfile": "dockerfile",
    ".patch": "diff",
    ".diff": "diff",
    ".xml": "xml",
    ".svg": "xml",
    ".ini": "ini",
    ".cfg": "ini",
    ".conf": "ini",
    ".env": "ini",
    ".mod": "go",
    ".sum": "go",
}

#: Extensionless / dotfile names the extension map cannot see.
FILENAME_LANGUAGES = {
    "makefile": "makefile",
    "gnumakefile": "makefile",
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
    "caddyfile": "dockerfile",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "config.ru": "ruby",
    "jenkinsfile": "groovy",
    "vagrantfile": "ruby",
    ".gitignore": "ignore",
    ".gitattributes": "ignore",
    ".dockerignore": "ignore",
    ".editorconfig": "ini",
    ".env": "ini",
    "go.mod": "go",
    "go.sum": "go",
}


def _unquote(path: str) -> str:
    if len(path) >= 2 and path[0] == path[-1] == '"':
        return path[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
    return path


def _header_path(line: str) -> str:
    rest = line[len("diff --git ") :]
    if " b/" in rest:
        return _unquote(rest[rest.index(" b/") + 3 :])
    return _unquote(rest.split(" ", 1)[-1])


def parse_diff(text: str) -> list[dict[str, Any]]:
    """Unified diff -> ``DiffFile`` dicts with ``DiffLine`` hunks."""
    files: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    in_hunk = False
    old_no = new_no = 0
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            current = {
                "path": _header_path(line),
                "status": "modified",
                "added": 0,
                "removed": 0,
                "hunks": [],
            }
            files.append(current)
            in_hunk = False
            continue
        if current is None:
            continue
        match = _HUNK.match(line)
        if match:
            in_hunk = True
            old_no, new_no = int(match.group(1)), int(match.group(2))
            current["hunks"].append({"type": "hunk", "text": line})
            continue
        if not in_hunk:
            if line.startswith("new file mode"):
                current["status"] = "added"
            elif line.startswith("deleted file mode"):
                current["status"] = "deleted"
            elif line.startswith("rename to "):
                current["status"] = "renamed"
                current["path"] = _unquote(line[len("rename to ") :])
            elif line.startswith("+++ ") and line[4:] != "/dev/null":
                path = _unquote(line[4:])
                current["path"] = path[2:] if path.startswith("b/") else path
            continue
        if line.startswith("+"):
            current["hunks"].append({"type": "add", "text": line, "new_line": new_no})
            current["added"] += 1
            new_no += 1
        elif line.startswith("-"):
            current["hunks"].append({"type": "remove", "text": line, "old_line": old_no})
            current["removed"] += 1
            old_no += 1
        elif line.startswith(" "):
            current["hunks"].append(
                {"type": "context", "text": line, "old_line": old_no, "new_line": new_no}
            )
            old_no += 1
            new_no += 1
    return files


def changed_lines(files: list[dict[str, Any]]) -> list[int]:
    """New-side line numbers added by a diff (all of its files)."""
    return sorted(
        line["new_line"] for file in files for line in file["hunks"] if line["type"] == "add"
    )


def parse_name_status(output: str) -> dict[str, str]:
    """``git diff --name-status -z`` -> path -> TreeNode status."""
    parts = [part for part in output.split("\0")]
    statuses: dict[str, str] = {}
    index = 0
    while index < len(parts) and parts[index]:
        code = parts[index][0]
        if code in "RC":
            statuses[parts[index + 2]] = "renamed" if code == "R" else "added"
            index += 3
        else:
            statuses[parts[index + 1]] = _NAME_STATUS.get(code, "modified")
            index += 2
    return statuses


def build_tree(paths: list[str], statuses: dict[str, str]) -> list[dict[str, Any]]:
    """Repository-relative paths -> nested ``TreeNode`` list, directories first."""
    root: dict[str, Any] = {}
    for path in paths:
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node.setdefault(parts[-1], None)

    def convert(node: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
        dirs = sorted(name for name, child in node.items() if child is not None)
        files = sorted(name for name, child in node.items() if child is None)
        out: list[dict[str, Any]] = []
        for name in dirs:
            path = posixpath.join(prefix, name)
            out.append(
                {"name": name, "path": path, "type": "dir", "children": convert(node[name], path)}
            )
        for name in files:
            path = posixpath.join(prefix, name)
            out.append({"name": name, "path": path, "type": "file", "status": statuses.get(path)})
        return out

    return convert(root, "")


def change_stat(added: int | None, removed: int | None) -> dict[str, Any] | None:
    """``ChangeStat`` display (Unicode minus), or None when nothing changed."""
    if not added and not removed:
        return None
    return {
        "added": f"+{added or 0:,}",
        "removed": f"{MINUS}{removed or 0:,}",
        "added_count": added or 0,
        "removed_count": removed or 0,
    }


def language(path: str) -> str | None:
    name = posixpath.basename(path).lower()
    if name in FILENAME_LANGUAGES:
        return FILENAME_LANGUAGES[name]
    # Dockerfile.dev / Dockerfile.prod and docker-compose.yml stay covered by ext.
    if name.startswith("dockerfile."):
        return "dockerfile"
    return LANGUAGES.get(posixpath.splitext(path)[1].lower())


def file_lines(content: str, changed: set[int]) -> list[dict[str, Any]]:
    texts = content.split("\n")
    if texts and texts[-1] == "":
        texts.pop()
    return [
        {"n": number, "text": text, "changed": number in changed}
        for number, text in enumerate(texts, start=1)
    ]
