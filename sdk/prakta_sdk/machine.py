"""The :class:`Machine` protocol plugins use to reach a daemon.

The server implements this protocol against a daemon WebSocket hub (one
:class:`Machine` handle per connected daemon); plugins receive it through
:meth:`Worker.check`/:meth:`Worker.start`. The wire protocol is
``schemas/machine.yaml``; the dataclasses here and the schema share field
names.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class Line:
    """One output line with its 1-based line number.

    stdout and stderr share one numbering; ``stream`` tells them apart so a
    line protocol on stdout is never fed stderr noise.
    """

    no: int
    text: str
    stream: str = "stdout"


@dataclass(frozen=True, slots=True)
class FileEntry:
    name: str
    path: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0


@dataclass(frozen=True, slots=True)
class GitResult:
    """Result of a git invocation. ``code`` is the exit code (0 success)."""

    code: int
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True, slots=True)
class MachineInfo:
    """What a daemon reports in its hello."""

    id: str
    name: str
    daemon_version: str
    info: dict[str, Any] = field(default_factory=dict)
    projects_dir: str = ""
    claude_config_dir: str = ""
    os: str = ""
    arch: str = ""


class Process(Protocol):
    """A spawned process on a machine, owned by the daemon.

    Output is spooled on the daemon with line numbers; :meth:`lines` can
    resume from any line, including after the WebSocket reconnects.
    """

    id: str

    async def write(self, data: bytes | str) -> None:
        """Write to the process stdin."""
        ...

    async def close_stdin(self) -> None:
        """Half-close stdin; safe to call once."""
        ...

    def lines(self, after_line: int = 0) -> AsyncIterator[Line]:
        """Yield output lines after ``after_line`` (0 = from the start),
        following live output until the process exits."""
        ...

    async def stop(self, grace: float = 10.0) -> None:
        """SIGTERM the process group, SIGKILL after ``grace`` seconds."""
        ...

    async def wait(self) -> int:
        """Await exit and return the exit code."""
        ...


@runtime_checkable
class Machine(Protocol):
    """Operations a worker plugin may perform on a machine.

    Implementations are the server's daemon handles; the SDK defines only
    the contract. Paths are interpreted on the daemon's filesystem.
    ``info`` is the machine record (``info.info["home"]`` is the daemon
    user's home directory; ``claude_config_dir`` is a per-machine setting).
    """

    id: str
    info: MachineInfo

    async def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        *,
        stdin: bool = True,
    ) -> Process:
        """Start ``argv`` in its own process group.

        ``env`` is laid over the daemon environment (never a replacement).
        With ``stdin=False`` the process gets /dev/null as stdin.
        """
        ...

    async def reattach(self, process_id: str) -> Process:
        """Reattach to a process the daemon still runs or has spooled."""
        ...

    async def read_file(self, path: str) -> str:
        """Read a UTF-8 text file."""
        ...

    async def write_file(self, path: str, content: str) -> None:
        """Write a text file atomically, creating parent directories."""
        ...

    async def list_dir(self, path: str) -> list[FileEntry]:
        """List one directory (not recursive)."""
        ...

    async def exists(self, path: str) -> bool:
        """Whether ``path`` exists."""
        ...

    async def git(self, args: Sequence[str], cwd: str) -> GitResult:
        """Run a git command in ``cwd`` and return captured output."""
        ...


async def capture(
    machine: Machine,
    argv: Sequence[str],
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> GitResult:
    """Run a short command on ``machine`` (stdin closed) and collect its
    output; ``code`` is the exit code, 127 when it could not be started."""
    try:
        process = await machine.spawn(argv, cwd=cwd, env=env, stdin=False)
    except Exception as exc:  # noqa: BLE001 - each Machine raises its own spawn error
        return GitResult(127, "", f"{type(exc).__name__}: {exc}")
    out: list[str] = []
    err: list[str] = []
    async for line in process.lines():
        (out if line.stream == "stdout" else err).append(line.text)
    code = await process.wait()
    return GitResult(code, "\n".join(out), "\n".join(err))


#: Where to ask an engine about itself. Engines apply the settings of the folder
#: they start in, and the daemon's own, the home directory, has the owner's.
NEUTRAL_CWD = "/"


async def ask_engine(
    machine: Machine,
    argv: Sequence[str],
    messages: Sequence[Mapping[str, Any]],
    is_reply: Callable[[dict[str, Any]], bool],
    *,
    env: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any] | None:
    """Start a JSON-lines engine in :data:`NEUTRAL_CWD`, write ``messages`` and
    return the first line ``is_reply`` accepts, then end the process. None when
    it exits, fails to start or stays silent for ``timeout`` seconds."""
    try:
        process = await machine.spawn(argv, cwd=NEUTRAL_CWD, env=env)
    except Exception:  # noqa: BLE001 - each Machine raises its own spawn error
        return None

    async def exchange() -> dict[str, Any] | None:
        for message in messages:
            await process.write(json.dumps(message) + "\n")
        async for line in process.lines():
            if line.stream != "stdout":
                continue
            try:
                reply = json.loads(line.text)
            except ValueError:
                continue
            if isinstance(reply, dict) and is_reply(reply):
                return reply
        return None

    try:
        return await asyncio.wait_for(exchange(), timeout)
    except Exception:  # noqa: BLE001 - a silent or broken engine has no answer
        return None
    finally:
        with contextlib.suppress(Exception):
            await process.stop(1.0)


def home_path(machine: Machine, path: str) -> str:
    """Resolve a leading ``~`` against the machine user's home directory."""
    home = str(machine.info.info.get("home") or "")
    if home and (path == "~" or path.startswith("~/")):
        return home + path[1:]
    return path
