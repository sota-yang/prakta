"""Every change the ops commands make goes through :class:`Runner`, so a dry
run can print the change instead of making it."""

from __future__ import annotations

import asyncio
import inspect
import os
import shlex
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol


def open_private(path: Path) -> BinaryIO:
    """Open ``path`` for writing, readable by its owner only."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")


class OpsError(Exception):
    """An ops step failed; the message tells the owner what to do next."""


@dataclass(frozen=True, slots=True)
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class Clock(Protocol):
    """Time for health checks and waits; tests pass a fake."""

    def monotonic(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    answer = input(f"{question} [Y/n] ").strip().lower()
    return answer in ("", "y", "yes")


class Runner:
    """Runs commands and file changes, or only prints them when ``dry_run``.

    :meth:`probe` is for read-only queries and runs in dry runs too;
    :meth:`run` and :meth:`do` change the machine and are listed in
    :attr:`actions`. Values passed to :meth:`redact` never reach the output.
    Tests override :meth:`execute`.
    """

    def __init__(
        self,
        *,
        dry_run: bool = False,
        echo: Callable[[str], None] = print,
        confirm: Callable[[str], bool] = _ask,
    ) -> None:
        self.dry_run = dry_run
        self.actions: list[str] = []
        self._echo = echo
        self._confirm = confirm
        self._secrets: set[str] = set()

    def redact(self, *values: str) -> None:
        self._secrets.update(value for value in values if value)

    def say(self, message: str) -> None:
        self._echo(self._hide(message))

    def confirm(self, question: str) -> bool:
        """Ask the owner; a dry run assumes yes and says it would ask."""
        if self.dry_run:
            self.say(f"would ask: {question}")
            return True
        return self._confirm(question)

    def describe(self, argv: Sequence[str]) -> str:
        return self._hide(shlex.join(str(arg) for arg in argv))

    async def probe(
        self, argv: Sequence[str], *, cwd: Path | None = None, env: Mapping[str, str] | None = None
    ) -> Result:
        try:
            return await self.execute(argv, cwd=cwd, env=env)
        except FileNotFoundError:
            return Result(127, "", f"{argv[0]}: command not found")

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin_path: Path | None = None,
        stdout_path: Path | None = None,
        check: bool = True,
    ) -> Result:
        description = self.describe(argv)
        if stdin_path:
            description += f" < {stdin_path}"
        if stdout_path:
            description += f" > {stdout_path}"
        self._record(f"run {description}")
        if self.dry_run:
            return Result(0)
        try:
            result = await self.execute(
                argv, cwd=cwd, env=env, stdin_path=stdin_path, stdout_path=stdout_path
            )
        except FileNotFoundError:
            result = Result(127, "", f"{argv[0]}: command not found")
        if check and not result.ok:
            detail = self._hide((result.stderr or result.stdout).strip()[-2000:])
            raise OpsError(f"`{description}` failed (exit {result.returncode}): {detail}")
        return result

    async def do(
        self,
        description: str,
        action: Callable[[], Awaitable[object] | object],
        *,
        preview: str = "",
    ) -> None:
        """Make one change; a dry run prints ``preview`` (e.g. a file body) under it."""
        self._record(description)
        if self.dry_run:
            if preview:
                self._echo("".join(f"    {line}\n" for line in preview.splitlines()).rstrip())
            return
        outcome = action()
        if inspect.isawaitable(outcome):
            await outcome

    async def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin_path: Path | None = None,
        stdout_path: Path | None = None,
    ) -> Result:
        """Start one process and wait for it."""
        full_env = {**os.environ, **env} if env else None
        stdin = stdin_path.open("rb") if stdin_path else asyncio.subprocess.DEVNULL
        stdout = open_private(stdout_path) if stdout_path else asyncio.subprocess.PIPE
        try:
            process = await asyncio.create_subprocess_exec(
                *[str(arg) for arg in argv],
                cwd=cwd,
                env=full_env,
                stdin=stdin,
                stdout=stdout,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await process.communicate()
        finally:
            for handle in (stdin, stdout):
                if not isinstance(handle, int):
                    handle.close()
        return Result(
            process.returncode or 0,
            (out or b"").decode(errors="replace"),
            (err or b"").decode(errors="replace"),
        )

    def _record(self, action: str) -> None:
        action = self._hide(action)
        self.actions.append(action)
        self._echo(f"would {action}" if self.dry_run else f"==> {action}")

    def _hide(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text
