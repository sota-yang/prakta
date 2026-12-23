"""Seed step: Projects as real git repos under ``seed.home / 'demo-projects'``, with
branches/worktrees and commits that reproduce the demo diffs and idle/live branches.

The initial checkouts are created with local git (the daemon runs as the same OS
user); branch worktrees and their commits go through the machine handle so the
daemon's git view is the one the facade diffs.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from prakta_demo.world import Seed

# Largest removed count in the world is 31 (noeta/overview-cards); the README
# seeded into every repo keeps enough lines for every branch to delete exactly
# its world count without touching the additions side.
README_LINES = 80

GIT_IDENTITY = ["-c", "user.name=Prakta Demo", "-c", "user.email=demo@prakta.local"]


def _git(args: list[str], cwd: Path) -> None:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {cwd}: {result.stderr.strip()}")


def _line_count(value: str) -> int:
    """Parse world change counts such as ``"+38"``, a U+2212 minus count, or ``"+1,204"``."""
    if not value:
        return 0
    digits = re.sub(r"[^0-9]", "", value)
    return int(digits) if digits else 0


def _content_for(name: str) -> str:
    """A few plausible lines for a sampled file, tuned by extension."""
    base = Path(name).name
    if name.endswith(".py"):
        return (
            f'"""Demo module {base}."""\n\n'
            "from __future__ import annotations\n\n\n"
            "def run() -> dict[str, int]:\n"
            '    """Return the demo counters."""\n'
            "    return {'ok': 1}\n"
        )
    if name.endswith((".ts", ".tsx", ".js", ".jsx")):
        return f"// Demo module {base}\n\nexport function run(): number {{\n  return 1;\n}}\n"
    if name.endswith(".md"):
        return f"# {base}\n\nDemo notes for the seed world.\n"
    if name.endswith(".toml"):
        return '[project]\nname = "demo"\nversion = "0.1.0"\n'
    if name.endswith((".json", ".yaml", ".yml")):
        return '{\n  "name": "demo",\n  "version": "0.1.0"\n}\n'
    return f"# {base}\nDemo file for the seed world.\n"


def _readme(project_id: str) -> str:
    lines = [f"# {project_id}", "", "Demo checkout seeded by prakta-demo.", "", "## Status", ""]
    lines += [f"- line {i:03d}: demo fixture content" for i in range(1, README_LINES - 5)]
    return "\n".join(lines) + "\n"


def _sample_files(sample: list[dict[str, Any]]) -> dict[str, str]:
    """Flatten ``repo_tree_sample`` into repo-relative path -> content.

    ``f`` nodes are ``[name]`` or ``[name, change-tag]``; ``d`` nodes carry
    ``kids`` of the same shape.
    """
    files: dict[str, str] = {}
    for node in sample or []:
        if "f" in node:
            for entry in node["f"]:
                name = entry[0] if isinstance(entry, list) else entry
                files[str(name)] = _content_for(str(name))
        elif "d" in node:
            directory = str(node["d"])
            for entry in node.get("kids", []):
                name = entry[0] if isinstance(entry, list) else entry
                files[f"{directory}/{name}"] = _content_for(str(name))
    return files


def _create_repo(root: Path, project: dict[str, Any], base_branch: str = "main") -> None:
    """Build one initial commit with the sampled tree plus a long README.

    ``base_branch`` differs from ``main`` when the world itself has a branch
    called ``main``: the facade creates branches with ``worktree add -b <name>``,
    which cannot recreate an existing default branch.
    """
    if root.exists():
        # Re-running the seed against a reused home: keep the existing checkout.
        return
    root.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q", "-b", base_branch], root)
    files = _sample_files(project.get("repo_tree_sample") or [])
    files["README.md"] = _readme(str(project["id"]))
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git([*GIT_IDENTITY, "add", "-A"], root)
    _git([*GIT_IDENTITY, "commit", "-q", "-m", f"Initial demo tree for {project['id']}"], root)


async def _seed_branch(
    seed: Seed,
    handle: Any,
    project_real_id: str,
    world_branch: dict[str, Any],
) -> dict[str, Any]:
    """Create the worktree branch and commit edits reproducing its diff counts."""
    name = str(world_branch["name"])
    branch = await seed.container.projects.create_branch(project_real_id, name)
    branch_id = str(branch["id"])
    worktree = str(branch["worktree_path"])

    added = _line_count((world_branch.get("changes") or {}).get("added") or "")
    removed = _line_count((world_branch.get("changes") or {}).get("removed") or "")

    # Exactly `added` new lines: one new file, one line per count.
    if added:
        new_path = f"{worktree}/seed-changes/{name}.md"
        body = "\n".join(f"addition line {i + 1}" for i in range(added)) + "\n"
        await handle.write_file(new_path, body)

    # Exactly `removed` deleted lines: drop the first N README lines and keep
    # the rest byte-identical, so the diff has no compensating additions.
    if removed:
        readme = _readme(str(world_branch["project_id"]))
        readme_lines = readme.splitlines(keepends=True)
        await handle.write_file(f"{worktree}/README.md", "".join(readme_lines[removed:]))

    if added or removed:
        for args in (
            [*GIT_IDENTITY, "add", "-A"],
            [*GIT_IDENTITY, "commit", "-q", "-m", f"Demo changes for {world_branch['id']}"],
        ):
            result = await handle.git(args, worktree)
            if result.code != 0:
                raise RuntimeError(f"git {' '.join(args)} failed in {worktree}: {result.stderr}")

    live = world_branch.get("listed_as") == "live"
    await seed.container.projects.touch_branch(branch_id, live=live)
    await seed.container.projects.sync_branch_facts(branch_id)
    seed.ids[str(world_branch["id"])] = branch_id
    return branch


async def seed(seed: Seed) -> None:
    projects = seed.world["projects"]
    branches = seed.world["branches"]
    repos_root = seed.home / "demo-projects"
    repos_root.mkdir(parents=True, exist_ok=True)

    main_machine = seed.ids.get("dev")
    if not main_machine:
        main = next(m for m in await seed.container.machines.list_machines() if m.get("is_main"))
        main_machine = str(main["id"])
    handle = await seed.container.machines.get(main_machine)

    branch_names_by_project: dict[str, set[str]] = {}
    for world_branch in branches:
        branch_names_by_project.setdefault(str(world_branch["project_id"]), set()).add(
            str(world_branch["name"])
        )

    project_ids: dict[str, str] = {}
    for world_project in projects:
        world_id = str(world_project["id"])
        repo_path = repos_root / world_id
        base_branch = "trunk" if "main" in branch_names_by_project.get(world_id, set()) else "main"
        _create_repo(repo_path, world_project, base_branch=base_branch)
        created = await seed.container.projects.create_project(
            {"mode": "path", "path": str(repo_path), "name": world_id}
        )
        real_id = str(created["id"])
        project_ids[world_id] = real_id
        seed.ids[world_id] = real_id

    for world_branch in branches:
        project_real_id = project_ids[str(world_branch["project_id"])]
        await _seed_branch(seed, handle, project_real_id, world_branch)
