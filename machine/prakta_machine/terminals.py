"""PTY terminals (``pty.*`` methods).

Terminals live as long as the daemon process, not just one socket: after a
reconnect the server re-attaches and receives what it missed from a bounded
scrollback. ``offset`` counts characters emitted since the terminal opened.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import fcntl
import os
import pwd
import secrets
import signal
import struct
import subprocess
import termios
from collections.abc import Awaitable, Callable
from typing import Any

from prakta_machine.errors import OpError
from prakta_machine.paths import resolve

SCROLLBACK = 256 * 1024

Send = Callable[[dict[str, Any]], Awaitable[None]]


def _set_size(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _login_shell() -> str:
    # A systemd user service has no SHELL; the account's shell is what the
    # owner gets in their own terminal.
    shell = os.environ.get("SHELL")
    if not shell:
        with contextlib.suppress(KeyError):
            shell = pwd.getpwuid(os.getuid()).pw_shell
    return shell or "/bin/sh"


def _controlling_tty() -> None:
    # Runs in the child between fork and exec: a new session that adopts
    # the PTY (stdin) as its controlling terminal, so job control works.
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


class Terminal:
    def __init__(self, pty_id: str, proc: subprocess.Popen[bytes], master: int) -> None:
        self.id = pty_id
        self.proc = proc
        self.master = master
        self.attached = True
        self.scrollback = ""
        self.offset = 0  # characters emitted so far
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def append(self, text: str) -> int:
        start = self.offset
        self.offset += len(text)
        self.scrollback = (self.scrollback + text)[-SCROLLBACK:]
        return start

    def since(self, after: int | None) -> tuple[str, int]:
        start = self.offset - len(self.scrollback)
        begin = start if after is None else max(after, start)
        return self.scrollback[begin - start :], begin


class TerminalManager:
    def __init__(self) -> None:
        self.terminals: dict[str, Terminal] = {}
        self.send: Send | None = None
        self._tasks: set[asyncio.Future[None]] = set()

    def detach_all(self) -> None:
        """The socket went away: stop pushing output until re-attached."""
        self.send = None
        for terminal in self.terminals.values():
            terminal.attached = False

    def open(
        self,
        cwd: str,
        argv: list[str] | None,
        env: dict[str, str] | None,
        cols: int,
        rows: int,
    ) -> dict[str, Any]:
        workdir = resolve(cwd)
        if not workdir.is_dir():
            raise OpError("not_found", f"cwd does not exist: {cwd}")
        command = argv or [_login_shell(), "-l"]
        master, slave = os.openpty()
        try:
            _set_size(slave, cols, rows)
            proc = subprocess.Popen(
                command,
                cwd=workdir,
                env={**os.environ, "TERM": "xterm-256color", **(env or {})},
                stdin=slave,
                stdout=slave,
                stderr=slave,
                preexec_fn=_controlling_tty,
                close_fds=True,
            )
        except OSError as exc:
            os.close(master)
            raise OpError("spawn_failed", f"{command[0]}: {exc.strerror or exc}") from exc
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        terminal = Terminal("t" + secrets.token_hex(6), proc, master)
        self.terminals[terminal.id] = terminal
        asyncio.get_running_loop().add_reader(master, self._readable, terminal)
        return {"pty_id": terminal.id, "pid": proc.pid}

    def get(self, pty_id: str) -> Terminal:
        terminal = self.terminals.get(pty_id)
        if terminal is None:
            raise OpError("not_found", f"unknown terminal {pty_id}")
        return terminal

    def _readable(self, terminal: Terminal) -> None:
        try:
            data = os.read(terminal.master, 65536)
        except BlockingIOError:
            return
        except OSError:  # EIO: every slave handle is closed, the shell is gone
            data = b""
        if not data:
            self._finish(terminal)
            return
        text = terminal.decoder.decode(data)
        if text:
            start = terminal.append(text)
            if terminal.attached:
                self._emit(
                    {"event": "pty.output", "pty_id": terminal.id, "data": text, "offset": start}
                )

    def _finish(self, terminal: Terminal) -> None:
        loop = asyncio.get_running_loop()
        loop.remove_reader(terminal.master)
        with contextlib.suppress(OSError):
            os.close(terminal.master)
        self.terminals.pop(terminal.id, None)

        async def reap() -> None:
            code = await asyncio.to_thread(terminal.proc.wait)
            if terminal.attached:
                exit_code = 128 - code if code < 0 else code
                self._emit({"event": "pty.exit", "pty_id": terminal.id, "exit_code": exit_code})

        self._track(loop.create_task(reap()))

    def _emit(self, event: dict[str, Any]) -> None:
        if self.send is not None:
            self._track(asyncio.ensure_future(self.send({"kind": "event", **event})))

    def _track(self, task: asyncio.Future[None]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def write(self, pty_id: str, data: bytes) -> dict[str, Any]:
        terminal = self.get(pty_id)
        view = memoryview(data)
        try:
            while view:
                try:
                    view = view[os.write(terminal.master, view) :]
                except BlockingIOError:
                    await asyncio.sleep(0.01)
        except OSError as exc:
            raise OpError("process_dead", f"terminal closed: {exc}") from exc
        return {}

    def resize(self, pty_id: str, cols: int, rows: int) -> dict[str, Any]:
        _set_size(self.get(pty_id).master, cols, rows)
        return {}

    def attach(self, pty_id: str, after: int | None) -> dict[str, Any]:
        terminal = self.get(pty_id)
        terminal.attached = True
        data, offset = terminal.since(after)
        return {"data": data, "offset": offset}

    def close(self, pty_id: str) -> dict[str, Any]:
        terminal = self.get(pty_id)
        self._signal_group(terminal, signal.SIGHUP)
        # A shell that ignores SIGHUP (traps, job control, a stuck child) would
        # otherwise linger forever. Escalate to SIGKILL shortly after.
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return {}

        def escalate() -> None:
            if terminal.proc.poll() is None:
                self._signal_group(terminal, signal.SIGKILL)

        # The loop keeps the scheduled handle alive until it fires.
        loop.call_later(3.0, escalate)
        return {}

    @staticmethod
    def _signal_group(terminal: Terminal, sig: int) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(terminal.proc.pid, sig)

    def close_all(self) -> None:
        for terminal in list(self.terminals.values()):
            with contextlib.suppress(OpError):
                self.close(terminal.id)
