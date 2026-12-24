"""The files noeta reaches from the server process for a conversation with others."""

from __future__ import annotations

import os
import pkgutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

FencedEnv: Any = pkgutil.resolve_name("prakta.noeta_host.fenced_env:FencedEnv")


@pytest.fixture
def places(tmp_path: Path) -> tuple[Path, Path, Any]:
    own, home = tmp_path / "own", tmp_path / "home"
    for folder in (own, home):
        folder.mkdir()
    (home / "login").write_text("s3cret")
    env = FencedEnv(
        str(own),
        sees=lambda path: Path(path).is_relative_to(tmp_path) and not path.startswith(str(home)),
        writes=[str(own)],
        sandbox=None,
        conversation="c",
    )
    return own, home, env


async def test_its_own_files_read_and_write_as_ever(places: tuple[Path, Path, Any]) -> None:
    own, _home, env = places
    await env.write_bytes("deep/a.txt", b"0123456789")
    os.chmod(own / "deep" / "a.txt", 0o750)
    await env.write_bytes("deep/a.txt", b"abcdefghij")
    (own / "link").symlink_to(own / "deep" / "a.txt")
    assert await env.read_bytes("link") == b"abcdefghij"
    assert await env.read_range("deep/a.txt", 2, 3) == b"cde"
    assert (own / "deep" / "a.txt").stat().st_mode & 0o777 == 0o750
    assert (await env.stat("link")).size == 10
    assert [bool(s) for s in await env.stat_many(["deep", "nothing"])] == [True, False]
    assert os.listdir(own / "deep") == ["a.txt"]
    with pytest.raises(FileNotFoundError):
        await env.read_bytes("nothing")
    os.mkfifo(own / "pipe")
    held = len(os.listdir("/dev/fd"))
    for path in ("pipe", "deep"):
        with pytest.raises(OSError, match="not a regular file"):
            await env.read_bytes(path)
    assert len(os.listdir("/dev/fd")) == held


async def test_what_is_only_read_is_not_written(
    places: tuple[Path, Path, Any], tmp_path: Path
) -> None:
    own, _home, env = places
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "SKILL.md").write_text("as it was")
    (own / "skills").symlink_to(skills)
    assert await env.read_bytes("skills/SKILL.md") == b"as it was"
    for path in ("skills/SKILL.md", "skills/new/SKILL.md", str(skills / "SKILL.md")):
        with pytest.raises(FileNotFoundError):
            await env.write_bytes(path, b"changed")
    assert [f.name for f in skills.iterdir()] == ["SKILL.md"]
    assert (skills / "SKILL.md").read_text() == "as it was"


async def test_a_link_leads_nowhere_else(places: tuple[Path, Path, Any]) -> None:
    own, home, env = places
    (own / "file").symlink_to(home / "login")
    (own / "folder").symlink_to(home)
    (own / "new").symlink_to(home / "planted")
    for path in ("file", "folder/login", str(home / "login"), "../home/login"):
        with pytest.raises(FileNotFoundError):
            await env.read_bytes(path)
        with pytest.raises(FileNotFoundError):
            await env.read_range(path, 0, 10)
        with pytest.raises(FileNotFoundError):
            await env.write_bytes(path, b"changed")
        assert await env.stat(path) is None
    assert await env.stat_many(["file", "folder"]) == [None, None]
    with pytest.raises(FileNotFoundError):
        await env.write_bytes("new", b"planted")
    assert os.listdir(home) == ["login"] and (home / "login").read_text() == "s3cret"


async def test_without_a_sandbox_only_skills_are_listed(
    places: tuple[Path, Path, Any], tmp_path: Path
) -> None:
    own, home, env = places
    env.sandbox = SimpleNamespace(unavailable=lambda: "bwrap is not installed")
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "SKILL.md").touch()
    (own / "rules").symlink_to(home)
    done = await env.run(["find", "-L", str(skills), "-type", "f"], timeout=10)
    assert done.stdout.decode().split() == [str(skills / "SKILL.md")]
    for argv in (["find", "-L", str(own / "rules")], ["find", "-L", "rules"], ["git", "status"]):
        with pytest.raises(FileNotFoundError):
            await env.run(argv)


async def test_a_folder_swapped_after_the_look_is_noticed(
    places: tuple[Path, Path, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    own, home, env = places
    (own / "folder").symlink_to(home)
    monkeypatch.setattr("os.path.realpath", lambda path, **_: str(path))
    with pytest.raises(FileNotFoundError):
        await env.read_bytes("folder/login")
    for path in ("folder/login", "folder/new/planted"):
        with pytest.raises(OSError):
            await env.write_bytes(path, b"changed")
    assert os.listdir(home) == ["login"] and (home / "login").read_text() == "s3cret"
