"""The changes and files panels against a real git repository, reached
through a machine stand-in that runs git locally."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points, version
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

import prakta_sdk
from prakta_plugin_branch_panels import ChangesPanel, FilesPanel

HERE = Path(__file__).resolve().parent
MANIFEST = HERE.parent / ".noeta-plugin" / "plugin.json"
EVENTS = json.loads((HERE.parents[2] / "schemas" / "events.schema.json").read_text())
SHAPE = jsonschema.Draft202012Validator(
    {"$ref": f"{EVENTS['$id']}#/$defs/Shape"},
    registry=Registry().with_resource(EVENTS["$id"], Resource.from_contents(EVENTS)),
)
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def run(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV}, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@dataclass
class LocalGitMachine:
    """The part of :class:`prakta_sdk.Machine` the panels use, on this host."""

    id: str = "main"
    info: prakta_sdk.MachineInfo = field(
        default_factory=lambda: prakta_sdk.MachineInfo(id="main", name="main", daemon_version="")
    )

    async def git(self, args: Sequence[str], cwd: str) -> prakta_sdk.GitResult:
        done = subprocess.run(
            ["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV}, capture_output=True, text=True
        )
        return prakta_sdk.GitResult(code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    async def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        *,
        stdin: bool = True,
    ) -> prakta_sdk.Process:
        raise NotImplementedError

    async def reattach(self, process_id: str) -> prakta_sdk.Process:
        raise NotImplementedError

    async def read_file(self, path: str) -> str:
        raise NotImplementedError

    async def write_file(self, path: str, content: str) -> None:
        raise NotImplementedError

    async def list_dir(self, path: str) -> list[prakta_sdk.FileEntry]:
        raise NotImplementedError

    async def exists(self, path: str) -> bool:
        raise NotImplementedError


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """``main`` plus a ``feature`` branch with committed, uncommitted and
    untracked changes; ``main`` moved on after the branch was cut."""
    root = tmp_path / "repo"
    root.mkdir()
    run(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text("*.log\n")
    (root / "README.md").write_text("hello\n")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("a\nb\nc\n")
    (root / "old.txt").write_text("old\n")
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("# Guide\n\nlong enough to be a rename\n")
    run(root, "add", "-A")
    run(root, "commit", "-q", "-m", "first")
    run(root, "checkout", "-q", "-b", "feature")
    (root / "src" / "app.py").write_text("a\nB\nc\n")
    (root / "src" / "new.py").write_text("print('new')\n")
    run(root, "rm", "-q", "old.txt")
    run(root, "mv", "docs/guide.md", "docs/manual.md")
    run(root, "add", "-A")
    run(root, "commit", "-q", "-m", "feature work")
    run(root, "checkout", "-q", "main")
    (root / "main-only.txt").write_text("not on the branch\n")
    run(root, "add", "-A")
    run(root, "commit", "-q", "-m", "main moves on")
    run(root, "checkout", "-q", "feature")
    (root / "README.md").write_text("hello\nworld\n")
    (root / "notes").mkdir()
    (root / "notes" / "todo.txt").write_text("todo\n")
    (root / "debug.log").write_text("ignored\n")
    return root


def target(repo: Path, base: str = "main") -> prakta_sdk.PanelTarget:
    return prakta_sdk.PanelTarget(
        kind="branch",
        id="repo/feature",
        machine=LocalGitMachine(),
        path=str(repo),
        branch="feature",
        base=base,
    )


async def test_changes_cover_commits_edits_and_new_files(repo: Path) -> None:
    shape = await ChangesPanel().data(prakta_sdk.PluginContext(name="branch_panels"), target(repo))

    assert isinstance(shape, prakta_sdk.Diff)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert (shape.base, shape.head) == ("main", "feature")
    summary = [(f.path, f.old_path, f.additions, f.deletions) for f in shape.files]
    assert summary == [
        ("README.md", "", 1, 0),
        ("docs/manual.md", "docs/guide.md", 0, 0),
        ("old.txt", "", 0, 1),
        ("src/app.py", "", 1, 1),
        ("src/new.py", "", 1, 0),
        ("notes/todo.txt", "", 1, 0),
    ]
    app = next(f for f in shape.files if f.path == "src/app.py")
    assert app.patch.splitlines() == ["@@ -1,3 +1,3 @@", " a", "-b", "+B", " c"]
    assert "main-only.txt" not in {f.path for f in shape.files}


async def test_long_patches_are_cut(repo: Path) -> None:
    (repo / "big.txt").write_text("".join(f"line {i}\n" for i in range(50)))
    ctx = prakta_sdk.PluginContext(name="branch_panels", settings={"max_patch_lines": 10})
    shape = await ChangesPanel().data(ctx, target(repo))
    assert isinstance(shape, prakta_sdk.Diff)
    big = next(f for f in shape.files if f.path == "big.txt")
    lines = big.patch.splitlines()
    assert len(lines) == 11 and lines[-1] == "… 41 more lines"
    assert big.additions == 50


async def test_files_mark_what_the_branch_changed(repo: Path) -> None:
    shape = await FilesPanel().data(prakta_sdk.PluginContext(name="branch_panels"), target(repo))

    assert isinstance(shape, prakta_sdk.FileTree)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert shape.root == str(repo)

    def flat(nodes: tuple[prakta_sdk.FileNode, ...]) -> list[tuple[str, str]]:
        out = []
        for node in nodes:
            out.append((node.path + ("/" if node.is_dir else ""), node.mark))
            out += flat(node.children)
        return out

    assert flat(shape.nodes) == [
        ("docs/", ""),
        ("docs/manual.md", "modified"),
        ("notes/", ""),
        ("notes/todo.txt", "new"),
        ("src/", ""),
        ("src/app.py", "modified"),
        ("src/new.py", "new"),
        (".gitignore", ""),
        ("old.txt", "deleted"),
        ("README.md", "modified"),
    ]


async def test_a_missing_base_or_machine_is_an_error(repo: Path) -> None:
    ctx = prakta_sdk.PluginContext(name="branch_panels")
    with pytest.raises(RuntimeError, match="'develop' is not in this repository"):
        await ChangesPanel().data(ctx, target(repo, base="develop"))
    bare = prakta_sdk.PanelTarget(kind="branch", id="x")
    with pytest.raises(RuntimeError, match="no machine or worktree"):
        await FilesPanel().data(ctx, bare)


async def test_base_falls_back_to_the_setting(repo: Path) -> None:
    ctx = prakta_sdk.PluginContext(name="branch_panels", settings={"default_base": "main"})
    shape = await ChangesPanel().data(ctx, target(repo, base=""))
    assert isinstance(shape, prakta_sdk.Diff) and shape.base == "main"


def test_entry_points_and_manifest() -> None:
    panels = {ep.name: ep.load() for ep in entry_points(group=prakta_sdk.ENTRY_PANELS)}
    assert panels["changes"] is ChangesPanel
    assert panels["files"] is FilesPanel
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "branch_panels"
    assert manifest["version"] == version("prakta-plugin-branch-panels")
    assert manifest["api"] == prakta_sdk.API
