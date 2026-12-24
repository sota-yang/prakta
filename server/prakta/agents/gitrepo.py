"""The data-dir git repository, driven through the ``git`` command.

Git runs without the user's global and system configuration (no hooks,
signing or aliases of theirs) and without inherited ``GIT_*`` variables, so
a commit behaves the same on every machine.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from .values import FileCommit, RevertConflict

#: Only these are tracked; everything else in the data dir is ignored.
GITIGNORE = "/*\n!/.gitignore\n!/USER.md\n!/agents/\n"

_FIELD = "\x1f"
_RECORD = "\x1e"


class GitError(RuntimeError):
    pass


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        # A path is a file's name, whatever is in it, never a pattern.
        GIT_LITERAL_PATHSPECS="1",
        GIT_COMMITTER_NAME="prakta",
        GIT_COMMITTER_EMAIL="prakta@localhost",
        LC_ALL="C",
    )
    return env


def author_email(author: str) -> str:
    return f"{author}@prakta.local"


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root

    async def run(
        self,
        *args: str,
        input: bytes | None = None,
        check: bool = True,
        env: dict[str, str] | None = None,
    ) -> str:
        proc = await asyncio.create_subprocess_exec(
            "git",
            "-c",
            "core.quotepath=false",
            "-c",
            "core.autocrlf=false",
            *args,
            cwd=self.root,
            env={**_env(), **(env or {})},
            stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate(input)
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)}: {err.decode(errors='replace').strip()}")
        return out.decode("utf-8", errors="surrogateescape")

    async def init(self) -> None:
        await self.run("init", "-q", "-b", "main")

    async def has_commits(self) -> bool:
        return bool(await self._head())

    async def changed(self, paths: Sequence[str]) -> list[str]:
        """Paths under ``paths`` that differ from HEAD (untracked included)."""
        out = await self.run(
            "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--", *paths
        )
        found = []
        for path in (entry[3:] for entry in out.split("\0") if entry):
            # A folder is a repository of its own; git adds none without a commit.
            if not path.endswith("/") or await self._head(path):
                found.append(path)
        return found

    async def _head(self, folder: str = ".") -> str:
        out = await self.run("-C", folder, "rev-parse", "-q", "--verify", "HEAD", check=False)
        return out.strip()

    def _gone(self, path: str) -> bool:
        """Not there, or only seen through a link that took its folder's place."""
        file = self.root / path
        above = (folder for folder in file.parents if self.root in folder.parents)
        return not os.path.lexists(file) or any(folder.is_symlink() for folder in above)

    async def commit(self, paths: Sequence[str], *, author: str, message: str) -> FileCommit | None:
        """Commit the working-tree state of ``paths`` only; ``None`` when
        they hold no change."""
        # Not ``commit --only``: it fails where a folder took a file's place.
        await self.run("reset", "-q")
        paths = await self.changed(paths)
        gone = [path for path in paths if self._gone(path)]
        if gone:
            await self.run("rm", "-q", "--cached", "--ignore-unmatch", "--", *gone)
        if there := [path for path in paths if path not in gone]:
            await self.run("add", "-A", "--", *there)
        if not (await self.run("diff", "--cached", "--name-only", "-z")).strip("\0"):
            return None
        await self.run(
            "commit",
            "-q",
            "--no-verify",
            f"--author={author} <{author_email(author)}>",
            "-m",
            message,
        )
        found = await self.log(limit=1)
        return found[0]

    async def log(self, path: str | None = None, *, limit: int = 50) -> list[FileCommit]:
        fmt = _RECORD + _FIELD.join(("%H", "%h", "%an", "%aI", "%s"))
        args = ["log", f"-n{limit}", f"--format={fmt}", "--name-only", "-z"]
        if path is not None:
            args += ["--full-diff", "--", path]
        if not await self.has_commits():
            return []
        out = await self.run(*args)
        commits = []
        for record in out.split(_RECORD)[1:]:
            head, _, names = record.partition("\0")
            sha, short, author, at, subject = head.split(_FIELD)
            files = tuple(n.strip("\n") for n in names.split("\0") if n.strip("\n"))
            commits.append(
                FileCommit(
                    id=sha,
                    short_id=short,
                    at=datetime.fromisoformat(at),
                    author=author,
                    message=subject,
                    files=files,
                )
            )
        return commits

    async def show(self, revision: str, path: str) -> str | None:
        """``path``'s text at ``revision``, or ``None`` when it has none."""
        if not (await self.run("ls-tree", "--name-only", revision, "--", path)).strip():
            return None
        return await self.run("show", f"{revision}:{path}")

    async def diff(self, commit: str, path: str) -> str:
        """The change ``commit`` made to ``path`` (against its parent)."""
        return await self.run("show", "--format=", "--no-color", commit, "--", path)

    async def files(self, commit: str, folder: str) -> list[str]:
        """The files ``commit`` changed under ``folder``."""
        out = await self.run("show", "--format=", "--name-only", "-z", commit, "--", folder)
        return [name for name in out.strip("\0\n").split("\0") if name]

    async def resolve(self, commit: str) -> str:
        return (await self.run("rev-parse", "--verify", "-q", f"{commit}^{{commit}}")).strip()

    async def reverted(self, commit: str, path: str) -> str | None:
        """``path`` as it is at HEAD with ``commit``'s change to it undone
        (``None``: the file is gone then). Raises ``RevertConflict`` when the
        change no longer applies; nothing on disk changes."""
        patch = await self.run("show", "--format=", "--binary", "--no-color", commit, "--", path)
        if not patch.strip():
            raise RevertConflict(f"commit {commit[:12]} did not change {path}")
        index = self.root / ".git" / "prakta-revert.index"
        env = {"GIT_INDEX_FILE": str(index)}
        try:
            await self.run("read-tree", "HEAD", env=env)
            # Exact context first; then one line of it, so a later edit right
            # next to the change does not block undoing it.
            for context in ((), ("-C1",)):
                try:
                    await self.run(
                        "apply",
                        "-R",
                        "--cached",
                        *context,
                        "-",
                        input=patch.encode("utf-8", errors="surrogateescape"),
                        env=env,
                    )
                    break
                except GitError as exc:
                    failure = exc
            else:
                raise RevertConflict(
                    f"the change {commit[:12]} made to {path} no longer applies ({failure})"
                )
            if not (await self.run("ls-files", "--", path, env=env)).strip():
                return None
            return await self.run("show", f":{path}", env=env)
        finally:
            index.unlink(missing_ok=True)

    async def restore(self, path: str) -> bool:
        """Put ``path`` back as HEAD has it; ``False`` when HEAD has none."""
        if not (await self.run("ls-tree", "--name-only", "HEAD", "--", path, check=False)).strip():
            return False
        await self.run("checkout", "HEAD", "--", path)
        return True
