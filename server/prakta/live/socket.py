"""One ``/api/live`` WebSocket: the client protocol of ``schemas/api.yaml``
(``LiveClientMessage`` in, ``LiveServerMessage`` out)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Protocol

from starlette.websockets import WebSocket, WebSocketDisconnect

from .subscriptions import ALL_TOPICS, RESYNC

if TYPE_CHECKING:
    from .facade import Live

log = logging.getLogger("prakta.live")

TERMINAL_PREFIX = "terminal:"
# Clients name concrete topics only; wildcards are for in-process subscribers.
CLIENT_TOPIC = re.compile(r"^[a-z_]+(:[^\s*]{1,200})?$")

Send = Callable[[dict[str, Any]], Awaitable[None]]


class TerminalHandler(Protocol):
    """Serves ``terminal:<id>`` topics for the live socket.

    ``attach`` starts relaying one terminal to one socket through ``send``
    (``open``/``output``/``exit`` frames) and returns the coroutine function
    that stops it.
    """

    async def attach(self, terminal_id: str, send: Send) -> Callable[[], Awaitable[None]]: ...

    async def input(self, terminal_id: str, data: str) -> None: ...

    async def resize(self, terminal_id: str, cols: int, rows: int) -> None: ...


class LiveSocket:
    def __init__(self, live: Live, websocket: WebSocket) -> None:
        self.live = live
        self.websocket = websocket
        self.subscription = live.subscribe()
        # Held while a snapshot is built and sent, so changes queued
        # meanwhile reach the client after the snapshot, never before it.
        self.send_lock = asyncio.Lock()
        self.terminals: dict[str, Callable[[], Awaitable[None]]] = {}
        self.open = True

    async def run(self) -> None:
        await self.websocket.accept()
        pump = asyncio.create_task(self.pump())
        try:
            while True:
                try:
                    text = await self.websocket.receive_text()
                except (WebSocketDisconnect, RuntimeError):
                    break
                await self.handle(text)
        finally:
            self.open = False
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pump
            self.subscription.close()
            for detach in list(self.terminals.values()):
                with contextlib.suppress(Exception):
                    await detach()
            self.terminals.clear()

    async def send(self, frame: dict[str, Any]) -> None:
        if not self.open:
            return
        try:
            await self.websocket.send_text(json.dumps(frame, ensure_ascii=False))
        except (WebSocketDisconnect, RuntimeError):
            self.open = False

    async def send_locked(self, frame: dict[str, Any]) -> None:
        async with self.send_lock:
            await self.send(frame)

    async def pump(self) -> None:
        async for event in self.subscription:
            async with self.send_lock:
                if event.op == RESYNC:
                    await self.resync(event.topic)
                else:
                    await self.send({"topic": event.topic, "op": event.op, "data": event.data})
        # The subscription only ends on its own when the live block stops.
        self.open = False
        with contextlib.suppress(Exception):
            await self.websocket.close(code=1012)

    async def resync(self, topic: str) -> None:
        """Re-send snapshots; ``data: null`` tells the client to refetch."""
        topics = sorted(self.subscription.topics) if topic == ALL_TOPICS else [topic]
        for name in topics:
            if name.startswith(TERMINAL_PREFIX) or name not in self.subscription.topics:
                continue
            found, data = await self.live.snapshot(name)
            await self.send({"topic": name, "op": "snapshot", "data": data if found else None})

    async def handle(self, text: str) -> None:
        try:
            message = json.loads(text)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        op = message.get("op")
        if op == "ping":
            await self.send_locked({"op": "pong"})
        elif op == "subscribe":
            await self.subscribe(self.topics_of(message))
        elif op == "unsubscribe":
            await self.unsubscribe(self.topics_of(message))
        elif op in ("input", "resize"):
            await self.terminal_message(op, message)

    @staticmethod
    def topics_of(message: dict[str, Any]) -> list[str]:
        topics = message.get("topics")
        if not isinstance(topics, list):
            return []
        return [t for t in topics if isinstance(t, str) and CLIENT_TOPIC.match(t)]

    async def subscribe(self, topics: list[str]) -> None:
        for topic in dict.fromkeys(topics):
            if topic in self.subscription.topics:
                continue
            if topic.startswith(TERMINAL_PREFIX):
                await self.attach_terminal(topic)
                continue
            async with self.send_lock:
                self.subscription.add([topic])
                found, data = await self.live.snapshot(topic)
                # Always answered: what the client read before now may be older
                # than the subscription, and nothing else would tell it.
                await self.send({"topic": topic, "op": "snapshot", "data": data if found else None})

    async def unsubscribe(self, topics: list[str]) -> None:
        self.subscription.remove(topics)
        for topic in topics:
            detach = self.terminals.pop(topic, None)
            if detach is not None:
                with contextlib.suppress(Exception):
                    await detach()

    async def attach_terminal(self, topic: str) -> None:
        handler = self.live.terminal_handler
        if handler is None:
            return
        self.subscription.add([topic])
        try:
            self.terminals[topic] = await handler.attach(
                topic[len(TERMINAL_PREFIX) :], self.send_locked
            )
        except Exception:
            log.exception("live: attaching %s failed", topic)
            self.subscription.remove([topic])

    async def terminal_message(self, op: str, message: dict[str, Any]) -> None:
        topic = message.get("topic")
        handler = self.live.terminal_handler
        if not isinstance(topic, str) or topic not in self.terminals or handler is None:
            return
        terminal_id = topic[len(TERMINAL_PREFIX) :]
        try:
            if op == "input" and isinstance(message.get("data"), str):
                await handler.input(terminal_id, message["data"])
            elif op == "resize":
                cols, rows = message.get("cols"), message.get("rows")
                if isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0:
                    await handler.resize(terminal_id, cols, rows)
        except Exception:
            log.exception("live: terminal %s %s failed", topic, op)
