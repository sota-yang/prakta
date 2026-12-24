"""Skills a worker shares with Prakta's agents, copied onto its machine.

A skill is a folder holding ``SKILL.md``; a skills directory holds skill
folders. Agents read the server's skills directories in place; a worker may
run on another machine, so its plugin copies them into its own config dir
there with :func:`install_skills`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable
from pathlib import Path

from .machine import Machine, capture

log = logging.getLogger("prakta_sdk.skills")

#: Skills that serve the server-side chat agent only (they reach the running
#: server through PRAKTA_URL/PRAKTA_CLI and the owner token). Coding workers
#: run as external CLIs, often on another machine, so these are never copied
#: into a worker's config directory.
SERVER_ONLY_SKILLS = frozenset({"prakta-bots", "prakta-conversations", "prakta-plugins"})

#: Written into the target directory: the skills installed there last and a
#: digest of their files, so an unchanged set is not copied again.
MANIFEST = ".prakta-skills.json"


def skill_folders(sources: Iterable[str], *, exclude: Iterable[str] = ()) -> dict[str, Path]:
    """Skill name -> folder over every source directory; a later source
    wins a name. ``exclude`` drops skill folder names (server-only skills)."""
    skipped = set(exclude)
    found: dict[str, Path] = {}
    for source in sources:
        root = Path(source).expanduser()
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if child.is_dir() and not child.name.startswith(".") and child.name not in skipped:
                if (child / "SKILL.md").is_file():
                    found[child.name] = child
    return found


def _files(folder: Path) -> list[tuple[str, str]]:
    out = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            log.warning("skills: %s is not a UTF-8 text file; not copied", path)
            continue
        out.append((path.relative_to(folder).as_posix(), text))
    return out


async def install_skills(
    machine: Machine,
    sources: Iterable[str],
    target: str,
    *,
    exclude: Iterable[str] = (),
) -> list[str]:
    """Make ``target`` on ``machine`` hold exactly the skills found in
    ``sources`` (directories on the server's filesystem), each as
    ``<target>/<name>/``. Skills this function did not install there are
    left alone. Returns the installed names."""
    folders = skill_folders(sources, exclude=exclude)
    files = {name: _files(folder) for name, folder in folders.items()}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    manifest = f"{target.rstrip('/')}/{MANIFEST}"
    previous: list[str] = []
    if await machine.exists(manifest):
        try:
            data = json.loads(await machine.read_file(manifest))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            if data.get("digest") == digest:
                return sorted(folders)
            previous = [n for n in data.get("names") or [] if isinstance(n, str)]
    for name in sorted({*previous, *folders}):
        if name and "/" not in name and name not in (".", ".."):
            await capture(machine, ["rm", "-rf", f"{target.rstrip('/')}/{name}"])
    for name, entries in files.items():
        for relative, text in entries:
            await machine.write_file(f"{target.rstrip('/')}/{name}/{relative}", text)
    await machine.write_file(manifest, json.dumps({"names": sorted(folders), "digest": digest}))
    return sorted(folders)


async def install_skill_plugin(
    machine: Machine,
    sources: Iterable[str],
    root: str,
    *,
    name: str = "prakta-skills",
    exclude: Iterable[str] = (),
) -> str | None:
    """Lay the skills out as a Claude Code plugin directory at ``root``
    (``.claude-plugin/plugin.json`` plus ``skills/``), the shape
    ``--plugin-dir`` takes. Returns ``root``, or ``None`` when there are no
    skills to share."""
    sources = list(sources)
    if not skill_folders(sources, exclude=exclude):
        return None
    root = root.rstrip("/")
    manifest = {"name": name, "description": "Skills Prakta shares with its agents"}
    await machine.write_file(f"{root}/.claude-plugin/plugin.json", json.dumps(manifest))
    await install_skills(machine, sources, f"{root}/skills", exclude=exclude)
    return root
