"""Handles over a daemon socket: the :class:`prakta_sdk.Machine` blocks and plugins use.

Short operations fail with :class:`MachineOffline` while the daemon is away.
Process output, process exit and terminal output survive a reconnect: they
wait for the daemon to come back and resume where they left off.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import AsyncIterator, Sequence
from typing import TYPE_CHECKING, Any

from prakta_sdk import FileEntry, GitResult, Line, MachineInfo

from .connection import LOST, ConnectionLost, MachineError

if TYPE_CHECKING:
    from .facade import Machines

#: Request timeout for git/commands when the caller sets none (the daemon's own default).
COMMAND_TIMEOUT = 300.0


def _entry(data: dict[str, Any]) -> FileEntry:
    return FileEntry(
        name=data["name"],
        path=data["path"],
        is_dir=bool(data["is_dir"]),
        size=int(data.get("size", 0)),
        mtime=float(data.get("mtime", 0.0)),
    )


def _payload(data: bytes | str) -> dict[str, str]:
    if isinstance(data, bytes):
        return {"data": base64.b64encode(data).decode(), "encoding": "base64"}
    return {"data": data, "encoding": "utf-8"}


class RemoteProcess:
    """A daemon-owned process (:class:`prakta_sdk.Process`)."""

    def __init__(
        self, machines: Machines, machine_id: str, process_id: str, pid: int | None = None
    ) -> None:
        self._machines = machines
        self.machine_id = machine_id
        self.id = process_id
        self.pid = pid

    async def _request(
        self, method: str, params: dict[str, Any] | None = None, timeout: float | None = 60.0
    ) -> Any:
        connection = self._machines.connection(self.machine_id)
        return await connection.request(
            method, {"process_id": self.id, **(params or {})}, timeout=timeout
        )

    async def write(self, data: bytes | str) -> None:
        await self._request("process.write", _payload(data))

    async def close_stdin(self) -> None:
        await self._request("process.close_stdin")

    async def info(self) -> dict[str, Any]:
        """The daemon's ``ProcessInfo``: running, exit status, last line."""
        return await self._request("process.reattach")

    async def stop(self, grace: float = 10.0) -> None:
        await self._request("process.stop", {"grace": grace}, timeout=grace + 30)

    async def wait(self) -> int:
        while True:
            connection = await self._machines.wait_connection(self.machine_id)
            try:
                result = await connection.request(
                    "process.wait", {"process_id": self.id}, timeout=None
                )
            except ConnectionLost:
                continue
            return int(result["exit_code"])

    async def lines(self, after_line: int = 0) -> AsyncIterator[Line]:
        cursor = after_line
        while True:
            connection = await self._machines.wait_connection(self.machine_id)
            subscription = f"{self.id}.{uuid.uuid4().hex[:8]}"
            queue = connection.subscribe(subscription)
            try:
                await connection.request(
                    "process.subscribe",
                    {"process_id": self.id, "subscription": subscription, "after_line": cursor},
                )
                while True:
                    frame = await queue.get()
                    if frame is LOST:
                        break
                    if frame["event"] == "process.exit":
                        return
                    stream = frame.get("stream", "stdout")
                    for index, text in enumerate(frame["lines"]):
                        number = frame["first_no"] + index
                        if number > cursor:
                            cursor = number
                            yield Line(number, text, stream)
            except ConnectionLost:
                continue
            finally:
                connection.unsubscribe(subscription)


class Terminal:
    """A PTY on a machine, relayed to the shell by the live/api layer."""

    def __init__(self, machines: Machines, machine_id: str, pty_id: str, pid: int | None) -> None:
        self._machines = machines
        self.machine_id = machine_id
        self.id = pty_id
        self.pid = pid
        self.exit_code: int | None = None

    async def _request(self, method: str, **params: Any) -> Any:
        connection = self._machines.connection(self.machine_id)
        return await connection.request(method, {"pty_id": self.id, **params})

    async def write(self, data: str) -> None:
        await self._request("pty.input", data=data)

    async def resize(self, cols: int, rows: int) -> None:
        await self._request("pty.resize", cols=cols, rows=rows)

    async def close(self) -> None:
        await self._request("pty.close")

    async def output(self, after: int = 0) -> AsyncIterator[str]:
        """Text from character offset ``after`` (0 = the start of the kept
        scrollback), following live until the terminal exits."""
        seen = after
        while True:
            connection = await self._machines.wait_connection(self.machine_id)
            queue = connection.listen_terminal(self.id)
            try:
                attached = await connection.request(
                    "pty.attach", {"pty_id": self.id, "after": seen}
                )
                frames: list[dict[str, Any]] = [
                    {"event": "pty.output", "data": attached["data"], "offset": attached["offset"]}
                ]
                while True:
                    for frame in frames:
                        if frame["event"] == "pty.exit":
                            self.exit_code = int(frame["exit_code"])
                            return
                        start, data = int(frame["offset"]), frame["data"]
                        if start + len(data) <= seen:
                            continue
                        chunk = data[max(seen - start, 0) :]
                        seen = start + len(data)
                        if chunk:
                            yield chunk
                    frame = await queue.get()
                    if frame is LOST:
                        break
                    frames = [frame]
            except ConnectionLost:
                continue
            except MachineError as exc:
                if exc.code == "not_found":
                    return
                raise
            finally:
                connection.unlisten_terminal(self.id, queue)


class MachineHandle:
    """The concrete :class:`prakta_sdk.Machine` over one daemon.

    Beyond the SDK protocol it offers the extra file, command, scan and
    terminal operations the server blocks need. ``info`` is the machine
    record when the handle was taken (settings included).
    """

    def __init__(self, machines: Machines, info: MachineInfo) -> None:
        self._machines = machines
        self.id = info.id
        self.info = info

    @property
    def home(self) -> str:
        return str(self.info.info.get("home", ""))

    def expand(self, path: str) -> str:
        """Resolve a leading ``~`` against the daemon's home directory."""
        if (path == "~" or path.startswith("~/")) and self.home:
            return self.home + path[1:]
        return path

    async def _request(
        self, method: str, params: dict[str, Any], timeout: float | None = 60.0
    ) -> Any:
        return await self._machines.connection(self.id).request(method, params, timeout=timeout)

    async def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        *,
        stdin: bool = True,
    ) -> RemoteProcess:
        result = await self._request(
            "process.spawn",
            {"argv": list(argv), "cwd": cwd, "env": dict(env or {}), "stdin": stdin},
            timeout=30,
        )
        return RemoteProcess(self._machines, self.id, result["process_id"], result.get("pid"))

    async def reattach(self, process_id: str) -> RemoteProcess:
        info = await self._request("process.reattach", {"process_id": process_id})
        return RemoteProcess(self._machines, self.id, process_id, info.get("pid"))

    async def list_processes(self) -> list[dict[str, Any]]:
        return (await self._request("process.list", {}))["processes"]

    async def read_file(self, path: str, *, within: str | None = None) -> str:
        """``within``: refuse unless the real path is under that directory."""
        params = {"path": path} | ({"within": within} if within else {})
        return (await self._request("file.read", params))["data"]

    async def read_bytes(self, path: str) -> bytes:
        result = await self._request("file.read", {"path": path, "encoding": "base64"})
        return base64.b64decode(result["data"])

    async def write_file(self, path: str, content: str, *, within: str | None = None) -> None:
        params = {"path": path, **_payload(content)} | ({"within": within} if within else {})
        await self._request("file.write", params)

    async def write_bytes(self, path: str, content: bytes) -> None:
        await self._request("file.write", {"path": path, **_payload(content)})

    async def list_dir(self, path: str) -> list[FileEntry]:
        result = await self._request("file.list", {"path": path})
        return [_entry(entry) for entry in result["entries"]]

    async def exists(self, path: str) -> bool:
        return bool((await self._request("file.exists", {"path": path}))["exists"])

    async def stat(self, path: str) -> FileEntry | None:
        entry = (await self._request("file.stat", {"path": path}))["entry"]
        return _entry(entry) if entry else None

    async def copy_file(self, src: str, dst: str) -> None:
        await self._request("file.copy", {"src": src, "dst": dst})

    async def git(
        self, args: Sequence[str], cwd: str, *, timeout: float | None = None
    ) -> GitResult:
        params: dict[str, Any] = {"args": list(args), "cwd": cwd}
        if timeout is not None:
            params["timeout"] = timeout
        result = await self._request("git.run", params, timeout=(timeout or COMMAND_TIMEOUT) + 30)
        return GitResult(int(result["code"]), result.get("stdout", ""), result.get("stderr", ""))

    async def run(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        *,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> GitResult:
        """A short captured command; a missing executable raises ``spawn_failed``."""
        params: dict[str, Any] = {"argv": list(argv), "cwd": cwd, "env": dict(env or {})}
        if timeout is not None:
            params["timeout"] = timeout
        result = await self._request(
            "command.run", params, timeout=(timeout or COMMAND_TIMEOUT) + 30
        )
        return GitResult(int(result["code"]), result.get("stdout", ""), result.get("stderr", ""))

    async def find_repos(self, root: str, max_depth: int = 4) -> list[str]:
        result = await self._request(
            "git.find_repos", {"root": root, "max_depth": max_depth}, timeout=COMMAND_TIMEOUT
        )
        return list(result["repos"])

    async def open_terminal(
        self,
        cwd: str,
        *,
        cols: int = 120,
        rows: int = 30,
        argv: Sequence[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> Terminal:
        params: dict[str, Any] = {"cwd": cwd, "cols": cols, "rows": rows}
        if argv:
            params["argv"] = list(argv)
        if env:
            params["env"] = dict(env)
        result = await self._request("pty.open", params)
        return Terminal(self._machines, self.id, result["pty_id"], result.get("pid"))

    def terminal(self, pty_id: str) -> Terminal:
        """A handle to an existing terminal; :meth:`Terminal.output` re-attaches."""
        return Terminal(self._machines, self.id, pty_id, None)
