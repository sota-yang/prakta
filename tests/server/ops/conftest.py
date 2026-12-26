"""A fake machine for the ops block: commands are scripted (git runs for real
in a temporary checkout), time is fake, the health check is a callable."""

from __future__ import annotations

import subprocess
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest

from prakta.auth import Auth
from prakta.config import Config
from prakta.db import Database
from prakta.ops import Ops, Result, Runner, Source
from prakta.ops.runner import open_private

UNREACHABLE = "postgresql://nobody@127.0.0.1:1/prakta"


class FakeRunner(Runner):
    """Runs ``git`` for real; answers everything else from :attr:`answers`
    (first matching argv prefix wins, default exit 0)."""

    def __init__(self, *, dry_run: bool = False, confirm: bool = True) -> None:
        self.output: list[str] = []
        super().__init__(dry_run=dry_run, echo=self.output.append, confirm=lambda _: confirm)
        self.calls: list[list[str]] = []
        self.cwds: list[Path | None] = []
        self.answers: list[tuple[tuple[str, ...], Result, bool]] = []

    def answer(
        self, *prefix: str, returncode: int = 0, stdout: str = "", once: bool = False
    ) -> None:
        self.answers.append((prefix, Result(returncode, stdout), once))

    async def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin_path: Path | None = None,
        stdout_path: Path | None = None,
    ) -> Result:
        args = [str(arg) for arg in argv]
        self.calls.append(args)
        self.cwds.append(cwd)
        if args[0] == "git":
            done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
            return Result(done.returncode, done.stdout, done.stderr)
        if "pg_dump" in args and stdout_path is not None:
            with open_private(stdout_path) as out:
                out.write(b"PGDMP fake dump")
        for entry in self.answers:
            prefix, result, once = entry
            if tuple(args[: len(prefix)]) == prefix:
                if once:
                    self.answers.remove(entry)
                return result
        return Result(0)

    def ran(self, *prefix: str) -> list[list[str]]:
        return [call for call in self.calls if tuple(call[: len(prefix)]) == prefix]

    def text(self) -> str:
        return "\n".join(self.output)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / "VERSION").write_text(name)
    git(repo, "add", "VERSION")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", name)
    return git(repo, "rev-parse", "HEAD")


@dataclass
class Machine:
    """One fake machine: paths, a checkout, the runner, clock and health."""

    root: Path
    database_url: str
    runner: FakeRunner = field(default_factory=FakeRunner)
    clock: FakeClock = field(default_factory=FakeClock)
    healthy: Callable[[], bool] = lambda: True
    package: bool = False
    bin_dir: Path | None = None

    @property
    def home(self) -> Path:
        return self.root / "prakta"

    @property
    def checkout(self) -> Path:
        return self.root / "repo"

    @property
    def units(self) -> Path:
        return self.root / "config" / "systemd" / "user"

    def config(self) -> Config:
        return Config(
            database_url=self.database_url,
            home=self.home,
            data_dir=self.home / "data",
            secrets_path=self.home / "secrets.json",
            work_dir=self.home / "work",
        )

    def environ(self) -> dict[str, str]:
        return {
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "PATH": "/usr/bin:/bin",
            "HTTPS_PROXY": "http://proxy.example:3128",
            "PRAKTA_DATABASE_URL": "postgresql://must-not-leak",
            "PGHOST": "127.0.0.1",
            "PGPORT": "1",
        }

    def ops(self, db: Database | None = None, *, dry_run: bool = False) -> Ops:
        self.runner.dry_run = dry_run
        config = self.config()
        db = db or Database(self.database_url)
        bin_dir = self.bin_dir or self.root / "venv" / "bin"
        source = Source(bin_dir, None if self.package else self.checkout)

        async def health(url: str) -> bool:
            return self.healthy()

        return Ops(
            db,
            Auth(db, secrets_path=config.secrets_path),
            config=config,
            runner=self.runner,
            clock=self.clock,
            source=source,
            environ=self.environ(),
            health=health,
        )


@pytest.fixture
def machine(tmp_path: Path, database_url: str) -> Machine:
    found = Machine(tmp_path, database_url)
    found.checkout.mkdir()
    git(found.checkout, "init", "-q", "-b", "main")
    commit(found.checkout, "v1")
    found.runner.answer("uv", "tool", "dir", "--bin", stdout=str(tmp_path / "bin") + "\n")
    return found


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[Database]:
    """A freshly migrated schema ``prakta`` per test."""
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        await admin.execute("DROP SCHEMA IF EXISTS prakta CASCADE")
    database = Database(database_url, min_size=1, max_size=4)
    await database.open()
    await database.migrate()
    yield database
    await database.close()
