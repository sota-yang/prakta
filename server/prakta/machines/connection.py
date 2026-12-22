"""One authenticated daemon socket: request/response correlation and event routing."""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.websockets import WebSocket


class MachineError(Exception):
    """A daemon answered a request with an error (``schemas/machine.yaml`` codes)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}


class MachineOffline(RuntimeError):
    """The machine's daemon is not connected (or stayed away too long)."""


class ConnectionLost(MachineOffline):
    """The socket closed while a request or stream was in flight."""


#: Queued to every subscriber when the socket closes.
LOST = object()


class DaemonConnection:
    def __init__(
        self,
        machine_id: str,
        websocket: WebSocket,
        on_heartbeat: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        self.machine_id = machine_id
        self.websocket = websocket
        self.closed = asyncio.Event()
        self._on_heartbeat = on_heartbeat
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._subscriptions: dict[str, asyncio.Queue[Any]] = {}
        self._terminals: dict[str, set[asyncio.Queue[Any]]] = {}
        self._ids = itertools.count(1)
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def send(self, frame: dict[str, Any]) -> None:
        if self.closed.is_set():
            raise ConnectionLost(f"machine {self.machine_id} disconnected")
        text = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
        try:
            async with self._send_lock:
                await self.websocket.send_text(text)
        except Exception as exc:  # starlette/uvicorn raise several types on a dead socket
            self.close()
            raise ConnectionLost(f"machine {self.machine_id} disconnected") from exc

    async def request(
        self, method: str, params: dict[str, Any], *, timeout: float | None = 60.0
    ) -> Any:
        request_id = f"r{next(self._ids)}"
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self.send(
                {"kind": "request", "id": request_id, "method": method, "params": params}
            )
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as exc:
            raise MachineError("timeout", f"{method} got no answer in {timeout}s") from exc
        finally:
            self._pending.pop(request_id, None)

    async def serve(self, idle_timeout: float) -> None:
        """Read frames until the socket closes or stays silent past ``idle_timeout``."""
        try:
            while True:
                message = await asyncio.wait_for(self.websocket.receive(), idle_timeout)
                if message["type"] == "websocket.disconnect":
                    return
                text = message.get("text")
                if text is None and message.get("bytes") is not None:
                    text = message["bytes"].decode()
                if text:
                    self._dispatch(json.loads(text))
        except TimeoutError:
            return
        finally:
            self.close()

    def _dispatch(self, frame: dict[str, Any]) -> None:
        kind = frame.get("kind")
        if kind == "response":
            future = self._pending.get(frame.get("id", ""))
            if future is None or future.done():
                return
            if frame.get("ok", True) and "error" not in frame:
                future.set_result(frame.get("result"))
            else:
                error = frame.get("error") or {}
                future.set_exception(
                    MachineError(
                        error.get("code", "internal"),
                        error.get("message", ""),
                        error.get("details"),
                    )
                )
        elif kind == "event":
            self._route_event(frame)
        elif kind == "ping":
            self._spawn(self.send({"kind": "pong", "id": frame.get("id", "")}))

    def _route_event(self, frame: dict[str, Any]) -> None:
        event = frame.get("event")
        if event in ("process.output", "process.exit"):
            queue = self._subscriptions.get(frame.get("subscription", ""))
            if queue is not None:
                queue.put_nowait(frame)
        elif event in ("pty.output", "pty.exit"):
            for queue in self._terminals.get(frame.get("pty_id", ""), ()):
                queue.put_nowait(frame)
        elif event == "heartbeat":
            self._spawn(self._on_heartbeat(frame))

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda done: done.cancelled() or done.exception())

    def subscribe(self, subscription: str) -> asyncio.Queue[Any]:
        queue: asyncio.Queue[Any] = asyncio.Queue()
        if self.closed.is_set():
            queue.put_nowait(LOST)
        self._subscriptions[subscription] = queue
        return queue

    def unsubscribe(self, subscription: str) -> None:
        if self._subscriptions.pop(subscription, None) is not None and not self.closed.is_set():
            self._spawn(self._quiet_request("process.unsubscribe", {"subscription": subscription}))

    def listen_terminal(self, pty_id: str) -> asyncio.Queue[Any]:
        queue: asyncio.Queue[Any] = asyncio.Queue()
        if self.closed.is_set():
            queue.put_nowait(LOST)
        self._terminals.setdefault(pty_id, set()).add(queue)
        return queue

    def unlisten_terminal(self, pty_id: str, queue: asyncio.Queue[Any]) -> None:
        listeners = self._terminals.get(pty_id)
        if listeners is not None:
            listeners.discard(queue)
            if not listeners:
                del self._terminals[pty_id]

    async def _quiet_request(self, method: str, params: dict[str, Any]) -> None:
        try:
            await self.request(method, params, timeout=10)
        except (MachineError, MachineOffline):
            pass

    def close(self) -> None:
        if self.closed.is_set():
            return
        self.closed.set()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ConnectionLost(f"machine {self.machine_id} disconnected"))
        for queue in self._subscriptions.values():
            queue.put_nowait(LOST)
        for listeners in self._terminals.values():
            for queue in listeners:
                queue.put_nowait(LOST)
