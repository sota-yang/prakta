"""What Bots and Workers are told about a project: one Markdown file per
project under ``project-memory/`` in the data dir, written by the owner and by
Bots."""

from __future__ import annotations

import logging
import os
import re
import stat
from pathlib import Path

log = logging.getLogger(__name__)

NOTES_DIR = "project-memory"
NOTES_LIMIT = 12_000
_PROJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _path(data_dir: Path, project_id: str) -> Path | None:
    """The file, or ``None`` when the id cannot name one or a link stands
    anywhere below the data dir: it could point at memory nobody shared."""
    if _PROJECT_ID.fullmatch(project_id) is None:
        return None
    path = data_dir.resolve() / NOTES_DIR / f"{project_id}.md"
    if path.resolve() != path:
        log.warning("projects: project memory for %s is a link; ignored", project_id)
        return None
    return path


def read_notes(data_dir: Path, project_id: str) -> str:
    """The notes, cut at :data:`NOTES_LIMIT`; empty when there are none."""
    path = _path(data_dir, project_id)
    if path is None:
        return ""
    try:
        # O_NOFOLLOW closes the swap-after-resolve race; O_NONBLOCK keeps a
        # FIFO from stalling the read (it is then refused as not a file).
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise OSError(f"{path} is not a regular file")
        with open(fd, encoding="utf-8") as f:
            raw = f.read(NOTES_LIMIT + 1)
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("projects: cannot read project memory for %s: %s", project_id, exc)
        return ""
    notes = raw[:NOTES_LIMIT].strip()
    if notes and len(raw) > NOTES_LIMIT:
        notes += f"\n\n[Project memory truncated at {NOTES_LIMIT} characters.]"
    return notes


def write_notes(data_dir: Path, project_id: str, text: str) -> None:
    """Replace the notes; blank ones go. Raises ``ValueError`` when they
    cannot be kept or are longer than what would be read back."""
    path = _path(data_dir, project_id)
    if path is None:
        raise ValueError(f"no notes for {project_id!r}")
    if len(text) > NOTES_LIMIT:
        raise ValueError(f"项目说明最多 {NOTES_LIMIT} 字")
    if not text.strip():
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.new")
    fresh.write_text(text.strip() + "\n", encoding="utf-8")
    fresh.replace(path)
