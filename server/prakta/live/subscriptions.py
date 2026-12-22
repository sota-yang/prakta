"""In-process subscriptions with topic filtering."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

#: ``op`` of the event a subscriber gets when it may have missed changes
#: (the LISTEN connection dropped, its queue overflowed, an outbox row was
#: gone). ``topic`` is ``"*"`` for every topic or the one affected.
RESYNC = "resync"
ALL_TOPICS = "*"


@dataclass(frozen=True, slots=True)
class LiveEvent:
    """One change on a topic: ``op`` is snapshot|upsert|append|remove|resync."""

    topic: str
    op: str
    data: Any = None


def topic_matches(pattern: str, topic: str) -> bool:
    """``pattern`` is a topic, ``"*"`` or a ``"prefix:*"`` wildcard."""
    if pattern == topic or pattern == ALL_TOPICS:
        return True
    return pattern.endswith(":*") and topic.startswith(pattern[:-1])


class Subscription:
    """An async iterator of :class:`LiveEvent` for a changing set of topics.

    A full queue is dropped and replaced by one ``resync`` event, so a slow
    consumer never blocks the fan-out and learns that it must refetch.
    """

    def __init__(
        self,
        topics: Iterable[str],
        *,
        maxsize: int,
        on_close: Callable[[Subscription], None],
    ) -> None:
        self.topics: set[str] = set(topics)
        self._queue: asyncio.Queue[LiveEvent | None] = asyncio.Queue(maxsize=maxsize)
        self._on_close = on_close
        self.closed = False

    def add(self, topics: Iterable[str]) -> None:
        self.topics.update(topics)

    def remove(self, topics: Iterable[str]) -> None:
        self.topics.difference_update(topics)

    def matches(self, topic: str) -> bool:
        if topic == ALL_TOPICS:
            return True
        return any(topic_matches(pattern, topic) for pattern in self.topics)

    def offer(self, event: LiveEvent) -> None:
        if self.closed:
            return
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(LiveEvent(ALL_TOPICS, RESYNC))

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self._on_close(self)
        while not self._queue.empty():
            self._queue.get_nowait()
        self._queue.put_nowait(None)

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> LiveEvent:
        if self.closed and self._queue.empty():
            raise StopAsyncIteration
        event = await self._queue.get()
        if event is None:
            raise StopAsyncIteration
        return event

    async def get(self, timeout: float | None = None) -> LiveEvent:
        """The next event, waiting at most ``timeout`` seconds."""
        return await asyncio.wait_for(anext(self), timeout)

    async def __aenter__(self) -> Subscription:
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.close()
