"""The daemon's side of ``schemas/machine.yaml``: dial, hello, serve requests.

One :class:`Daemon` owns the runs and terminals for the life of the process
and keeps redialling the server with backoff; each successful dial is one
:class:`Session`. Process subscriptions are per session, so a reconnecting
server resubscribes from the last line it read.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from prakta_machine import commands, files
from prakta_machine.credentials import Credentials
from prakta_machine.errors import OpError
from prakta_machine.info import machine_info
from prakta_machine.paths import runs_dir
from prakta_machine.processes import ProcessManager
from prakta_machine.spool import SpooledLine
from prakta_machine.terminals import TerminalManager

PROTOCOL = 1
WS_PATH = "/machine/ws"
HELLO_TIMEOUT = 10.0
BACKOFF_MIN = 0.5
BACKOFF_MAX = 30.0
#: Errors that mean "try again later" rather than "this daemon is misconfigured".
RETRYABLE = (OSError, TimeoutError, WebSocketException, json.JSONDecodeError)

log = logging.getLogger("prakta_machine")


class Rejected(Exception):
    """The server refused the join token."""


def websocket_url(server: str) -> str:
    """``http(s)://host[:port][/prefix]`` -> the daemon WebSocket URL."""
    parts = urlsplit(server)
    scheme = {"http": "ws", "https": "wss"}.get(parts.scheme, parts.scheme)
    path = parts.path.rstrip("/")
    if not path.endswith(WS_PATH):
        path += WS_PATH
    return urlunsplit((scheme, parts.netloc, path, parts.query, ""))


def _dumps(message: dict[str, Any]) -> str:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"))


def _decode(params: dict[str, Any]) -> bytes:
    data = params["data"]
    if params.get("encoding") == "base64":
        return base64.b64decode(data)
    return data.encode()


async def handshake(ws: ClientConnection, token: str) -> dict[str, Any]:
    hello = {"kind": "hello", "protocol": PROTOCOL, "token": token, "info": machine_info()}
    await ws.send(_dumps(hello))
    try:
        reply = json.loads(await asyncio.wait_for(ws.recv(), HELLO_TIMEOUT))
    except ConnectionClosed as exc:
        if exc.rcvd is not None and exc.rcvd.code == 4401:
            raise Rejected("join token rejected") from exc
        raise
    if reply.get("kind") == "hello.ok":
        return reply
    if reply.get("kind") == "hello.error":
        raise Rejected(reply.get("error", {}).get("message", "join token rejected"))
    raise OpError("bad_request", f"unexpected reply to hello: {reply.get('kind')}")


def _connect(server: str) -> connect:
    return connect(
        websocket_url(server),
        max_size=None,  # output lines may be 64 MB
        open_timeout=HELLO_TIMEOUT,
        ping_interval=20,
        ping_timeout=20,
    )


async def verify(server: str, token: str) -> str:
    """One hello round trip; returns the machine id the token is bound to."""
    async with _connect(server) as ws:
        return (await handshake(ws, token))["machine_id"]


class Daemon:
    def __init__(self, credentials: Credentials) -> None:
        self.credentials = credentials
        self.processes = ProcessManager(runs_dir())
        self.terminals = TerminalManager()
        self.machine_id = credentials.machine_id

    async def run(self) -> None:
        """Serve until cancelled; raises :class:`Rejected` on a bad token."""
        await self.processes.start()
        delay = BACKOFF_MIN
        try:
            while True:
                try:
                    async with _connect(self.credentials.server) as ws:
                        ok = await handshake(ws, self.credentials.token)
                        self.machine_id = ok["machine_id"]
                        log.info("connected to %s as %s", self.credentials.server, self.machine_id)
                        delay = BACKOFF_MIN
                        await Session(self, ws, float(ok.get("heartbeat_interval", 15))).serve()
                    log.info("disconnected")
                except (*RETRYABLE, OpError) as exc:
                    log.info("server unreachable (%s); retrying in %.1fs", exc, delay)
                await asyncio.sleep(delay * random.uniform(0.8, 1.2))
                delay = min(delay * 2, BACKOFF_MAX)
        finally:
            self.terminals.close_all()
            await self.processes.close()


Handler = Callable[["Session", dict[str, Any]], Awaitable[Any]]


class Session:
    """One connected socket: request dispatch, subscriptions, heartbeat."""

    def __init__(self, daemon: Daemon, ws: ClientConnection, heartbeat_interval: float) -> None:
        self.daemon = daemon
        self.ws = ws
        self.heartbeat_interval = heartbeat_interval
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()
        self.subscriptions: dict[str, asyncio.Task[None]] = {}

    async def send(self, message: dict[str, Any]) -> None:
        async with self._send_lock:
            with contextlib.suppress(ConnectionClosed):
                await self.ws.send(_dumps(message))

    def _spawn(self, coro: Awaitable[Any]) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def serve(self) -> None:
        self.daemon.terminals.send = self.send
        heartbeat = asyncio.create_task(self._heartbeat())
        try:
            async for raw in self.ws:
                frame = json.loads(raw)
                kind = frame.get("kind")
                if kind == "request":
                    self._spawn(self._handle(frame))
                elif kind == "ping":
                    self._spawn(self.send({"kind": "pong", "id": frame.get("id", "")}))
        except ConnectionClosed:
            pass
        finally:
            heartbeat.cancel()
            for task in [*self._tasks, *self.subscriptions.values()]:
                task.cancel()
            self.daemon.terminals.detach_all()

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_interval)
            await self.send(
                {
                    "kind": "event",
                    "event": "heartbeat",
                    "at": datetime.now(UTC).isoformat(),
                    "processes": self.daemon.processes.running_count(),
                    "ptys": len(self.daemon.terminals.terminals),
                }
            )

    async def _handle(self, frame: dict[str, Any]) -> None:
        request_id = frame.get("id", "")
        handler = HANDLERS.get(frame.get("method", ""))
        try:
            if handler is None:
                raise OpError("unsupported", f"unknown method {frame.get('method')}")
            result = await handler(self, frame.get("params") or {})
            response: dict[str, Any] = {"ok": True, "result": result}
        except OpError as exc:
            response = {"ok": False, "error": exc.to_json()}
        except (KeyError, TypeError, ValueError) as exc:
            response = {"ok": False, "error": {"code": "bad_request", "message": repr(exc)}}
        except Exception as exc:
            log.exception("request %s failed", frame.get("method"))
            response = {"ok": False, "error": {"code": "internal", "message": repr(exc)}}
        await self.send({"kind": "response", "id": request_id, **response})

    async def _stream(self, subscription: str, process_id: str, after_line: int) -> None:
        processes = self.daemon.processes
        async for batch in processes.lines(process_id, after_line):
            for stream, group in itertools.groupby(batch, key=lambda line: line.stream):
                lines: list[SpooledLine] = list(group)
                await self.send(
                    {
                        "kind": "event",
                        "event": "process.output",
                        "process_id": process_id,
                        "subscription": subscription,
                        "stream": stream,
                        "first_no": lines[0].no,
                        "lines": [line.text for line in lines],
                    }
                )
        run = processes.get(process_id)
        await self.send(
            {
                "kind": "event",
                "event": "process.exit",
                "process_id": process_id,
                "subscription": subscription,
                **(run.exit or {"exit_code": -1, "signaled": False}),
                "last_line": run.last_line,
            }
        )
        self.subscriptions.pop(subscription, None)


# ------------------------------------------------------------------ handlers


async def _spawn(session: Session, params: dict[str, Any]) -> Any:
    run = await session.daemon.processes.spawn(
        list(params["argv"]),
        params.get("cwd"),
        dict(params.get("env") or {}),
        params.get("stdin", True),
    )
    return {"process_id": run.id, "pid": run.pid}


async def _write(session: Session, params: dict[str, Any]) -> Any:
    await session.daemon.processes.write(params["process_id"], _decode(params))
    return {}


async def _close_stdin(session: Session, params: dict[str, Any]) -> Any:
    await session.daemon.processes.close_stdin(params["process_id"])
    return {}


async def _stop(session: Session, params: dict[str, Any]) -> Any:
    return await session.daemon.processes.stop(params["process_id"], float(params.get("grace", 10)))


async def _wait(session: Session, params: dict[str, Any]) -> Any:
    return await session.daemon.processes.wait(params["process_id"])


async def _reattach(session: Session, params: dict[str, Any]) -> Any:
    return session.daemon.processes.get(params["process_id"]).info()


async def _list(session: Session, params: dict[str, Any]) -> Any:
    return {"processes": [run.info() for run in session.daemon.processes.runs.values()]}


async def _subscribe(session: Session, params: dict[str, Any]) -> Any:
    run = session.daemon.processes.get(params["process_id"])
    subscription = str(params["subscription"])
    previous = session.subscriptions.pop(subscription, None)
    if previous is not None:
        previous.cancel()
    session.subscriptions[subscription] = asyncio.create_task(
        session._stream(subscription, run.id, int(params.get("after_line", 0)))
    )
    return {"last_line": run.last_line}


async def _unsubscribe(session: Session, params: dict[str, Any]) -> Any:
    task = session.subscriptions.pop(str(params["subscription"]), None)
    if task is not None:
        task.cancel()
    return {}


async def _file_read(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(
        files.read, params["path"], params.get("encoding", "utf-8"), params.get("within")
    )


async def _file_write(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(
        files.write,
        params["path"],
        params["data"],
        params.get("encoding", "utf-8"),
        params.get("within"),
    )


async def _file_list(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(files.list_dir, params["path"])


async def _file_exists(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(files.exists, params["path"])


async def _file_stat(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(files.stat_path, params["path"])


async def _file_copy(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(files.copy, params["src"], params["dst"])


async def _git_run(session: Session, params: dict[str, Any]) -> Any:
    return await commands.git(list(params["args"]), params["cwd"], params.get("timeout"))


async def _git_find_repos(session: Session, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(
        commands.find_repos, params["root"], int(params.get("max_depth", 4))
    )


async def _command_run(session: Session, params: dict[str, Any]) -> Any:
    try:
        return await commands.run_command(
            list(params["argv"]), params.get("cwd"), params.get("env"), params.get("timeout")
        )
    except TimeoutError as exc:
        raise OpError("io_error", f"{params['argv'][0]} timed out") from exc


async def _pty_open(session: Session, params: dict[str, Any]) -> Any:
    session.daemon.terminals.send = session.send
    return session.daemon.terminals.open(
        params["cwd"],
        params.get("argv"),
        params.get("env"),
        int(params.get("cols", 120)),
        int(params.get("rows", 30)),
    )


async def _pty_input(session: Session, params: dict[str, Any]) -> Any:
    return await session.daemon.terminals.write(params["pty_id"], _decode(params))


async def _pty_resize(session: Session, params: dict[str, Any]) -> Any:
    return session.daemon.terminals.resize(
        params["pty_id"], int(params["cols"]), int(params["rows"])
    )


async def _pty_close(session: Session, params: dict[str, Any]) -> Any:
    return session.daemon.terminals.close(params["pty_id"])


async def _pty_attach(session: Session, params: dict[str, Any]) -> Any:
    session.daemon.terminals.send = session.send
    return session.daemon.terminals.attach(params["pty_id"], params.get("after"))


HANDLERS: dict[str, Handler] = {
    "process.spawn": _spawn,
    "process.write": _write,
    "process.close_stdin": _close_stdin,
    "process.stop": _stop,
    "process.wait": _wait,
    "process.reattach": _reattach,
    "process.list": _list,
    "process.subscribe": _subscribe,
    "process.unsubscribe": _unsubscribe,
    "file.read": _file_read,
    "file.write": _file_write,
    "file.list": _file_list,
    "file.exists": _file_exists,
    "file.stat": _file_stat,
    "file.copy": _file_copy,
    "git.run": _git_run,
    "git.find_repos": _git_find_repos,
    "command.run": _command_run,
    "pty.open": _pty_open,
    "pty.input": _pty_input,
    "pty.resize": _pty_resize,
    "pty.close": _pty_close,
    "pty.attach": _pty_attach,
}
