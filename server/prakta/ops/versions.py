"""Which Prakta is installed and how to put another version in its place."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

import prakta

from .runner import OpsError, Runner


@dataclass(frozen=True, slots=True)
class Source:
    """Where this Prakta runs from.

    ``bin_dir`` holds the ``prakta`` console script and the interpreter;
    ``checkout`` is the repository root when Prakta runs from a git checkout
    (a version is then a commit), else ``None`` (a version is a package
    version).
    """

    bin_dir: Path
    checkout: Path | None

    @property
    def prakta(self) -> Path:
        return self.bin_dir / "prakta"

    @property
    def python(self) -> Path:
        return self.bin_dir / "python"


@dataclass(frozen=True, slots=True)
class Version:
    """A commit of the checkout, or a package version."""

    kind: str  # "commit" | "package"
    ref: str

    @property
    def label(self) -> str:
        return self.ref[:12] if self.kind == "commit" else self.ref

    def to_json(self) -> dict[str, str]:
        return {"kind": self.kind, "ref": self.ref}

    @classmethod
    def from_json(cls, data: Any) -> Version | None:
        if isinstance(data, dict) and data.get("kind") in ("commit", "package"):
            return cls(str(data["kind"]), str(data["ref"]))
        return None


def detect_source() -> Source:
    # Not resolved: a venv's bin/python is a symlink to the base interpreter.
    bin_dir = Path(sys.executable).parent
    package = Path(prakta.__file__).resolve().parent
    root = package.parents[1]
    is_checkout = package == root / "server" / "prakta" and (root / ".git").exists()
    return Source(bin_dir, root if is_checkout else None)


async def current_version(runner: Runner, source: Source) -> Version:
    if source.checkout is None:
        return Version("package", package_version("prakta"))
    return Version("commit", await resolve_commit(runner, source.checkout, "HEAD"))


async def resolve_commit(runner: Runner, checkout: Path, ref: str) -> str:
    result = await runner.probe(
        ["git", "-C", str(checkout), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]
    )
    if not result.ok:
        raise OpsError(f"{ref!r} is not a commit in {checkout}")
    return result.stdout.strip()


async def ensure_clean(runner: Runner, checkout: Path) -> None:
    result = await runner.probe(
        ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=no"]
    )
    if result.stdout.strip():
        raise OpsError(f"{checkout} has uncommitted changes; commit or stash them first")


async def install(runner: Runner, source: Source, version: Version) -> None:
    """Put ``version`` in place; the running server keeps the old code until restarted."""
    if source.checkout is not None:
        if version.kind != "commit":
            raise OpsError(f"{source.checkout} is a checkout; it cannot install {version.label}")
        root = source.checkout
        # Already there (e.g. merged in place): keep the branch checked out.
        if await resolve_commit(runner, root, "HEAD") != version.ref:
            checkout = ["git", "-C", str(root), "checkout", "--quiet", "--detach", version.ref]
            await runner.run(checkout)
        await runner.run(["uv", "sync", "--locked"], cwd=root)
        # The server serves the shell from the checkout's web/shell/dist.
        if (root / "web" / "shell" / "package.json").is_file():
            await runner.run(["pnpm", "install", "--frozen-lockfile"], cwd=root)
            await runner.run(["pnpm", "--filter", "@prakta/shell", "build"], cwd=root)
        return
    if version.kind != "package":
        raise OpsError(f"Prakta is a package here; it cannot install commit {version.label}")
    python = str(source.python)
    await runner.run(["uv", "pip", "install", "--python", python, f"prakta=={version.ref}"])


async def installed_package_version(runner: Runner, source: Source) -> Version:
    """The package version now on disk (after an install, not the running one)."""
    code = "from importlib.metadata import version; print(version('prakta'))"
    result = await runner.probe([str(source.python), "-c", code])
    if not result.ok:
        raise OpsError(f"cannot read the installed Prakta version: {result.stderr.strip()}")
    return Version("package", result.stdout.strip())


async def install_daemon(runner: Runner, source: Source) -> None:
    """Install ``prakta-machine`` as its own uv tool, a copy apart from the server's
    environment: upgrading the server then never changes the code a running
    daemon or its run supervisors load."""
    if source.checkout is not None:
        package = str(source.checkout / "machine")
        await runner.run(
            ["uv", "tool", "install", "--force", "--reinstall-package", "prakta-machine", package]
        )
    else:
        await runner.run(["uv", "tool", "install", "--force", "--upgrade", "prakta-machine"])


async def daemon_executable(runner: Runner) -> Path:
    result = await runner.probe(["uv", "tool", "dir", "--bin"])
    if not result.ok:
        raise OpsError("uv not found; Prakta installs the machine daemon with `uv tool install`")
    return Path(result.stdout.strip()) / "prakta-machine"
