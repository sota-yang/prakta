"""Signing in to a plugin's accounts: the owner opens an address, and what the
plugin gets for it is saved without anybody copying it."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import prakta_sdk

#: How long starting to sign in waits for the address to show.
SHOW_TIMEOUT = 45.0
#: However long the addresses are good for, nobody waits longer than this.
SIGN_IN_TIMEOUT = 1800.0

#: Signs in and saves what it gives; the text says how it went. The second
#: argument is called once the owner confirmed and only saving is left.
Run = Callable[[prakta_sdk.ShowLink, Callable[[], None]], Awaitable[tuple[bool, str]]]


@dataclass(slots=True)
class SignIn:
    """One sign-in, from its start until somebody starts another."""

    state: Literal["starting", "waiting", "done", "failed"] = "starting"
    url: str = ""
    #: What to confirm at ``url`` while waiting; how it went after.
    text: str = ""
    #: Epoch seconds.
    expires_at: float = 0.0
    confirmed: bool = False

    def view(self) -> dict[str, Any]:
        waiting = self.state == "waiting"
        return {
            "state": self.state,
            "url": self.url if waiting else None,
            "text": self.text,
            "expires_at": self.expires_at if waiting else None,
        }


class SignIns:
    """The sign-ins of this process by plugin and account. They end with it:
    an address nobody waits at any more leads nowhere."""

    def __init__(self, changed: Callable[[], None] = lambda: None) -> None:
        self._changed = changed
        self._last: dict[tuple[str, str], SignIn] = {}
        self._work: dict[tuple[str, str], asyncio.Task[None]] = {}

    def of(self, plugin: str, account: str) -> SignIn | None:
        return self._last.get((plugin, account))

    async def start(self, plugin: str, account: str, run: Run) -> SignIn:
        """Begin one and return when its address is there or it ended. One
        under way is not begun again."""
        key = (plugin, account)
        work = self._work.get(key)
        if work is None or work.done():
            shown = asyncio.Event()
            made = self._last[key] = SignIn()
            work = asyncio.create_task(self._follow(made, run, shown))
            self._work[key] = work
            self._changed()
            waits = asyncio.create_task(shown.wait())
            await asyncio.wait(
                {work, waits}, timeout=SHOW_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
            )
            waits.cancel()
            return made
        return self._last[key]

    async def _follow(self, made: SignIn, run: Run, shown: asyncio.Event) -> None:
        def show(url: str, *, text: str = "", seconds: float = 600) -> None:
            made.state, made.url, made.text = "waiting", url, text
            made.expires_at = time.time() + seconds
            shown.set()
            self._changed()

        def confirmed() -> None:
            made.confirmed = True
            limit.reschedule(None)

        try:
            async with asyncio.timeout(SIGN_IN_TIMEOUT) as limit:
                ok, text = await run(show, confirmed)
        except TimeoutError:
            ok, text = False, "等待确认超时"
        made.state, made.text = "done" if ok else "failed", text
        self._changed()

    async def cancel(self, plugin: str, account: str | None = None) -> None:
        """Give up waiting for the owner, for one account or all of a plugin.
        What they confirmed already is still saved."""
        await self._end([k for k in self._last if k[0] == plugin and account in (None, k[1])])

    async def close(self) -> None:
        """Give up those under way."""
        await self._end(list(self._last))

    async def _end(self, keys: list[tuple[str, str]]) -> None:
        ending = []
        for key in keys:
            work = self._work.pop(key, None)
            if work is not None and not work.done():
                ending.append(work)
                if not self._last[key].confirmed:
                    del self._last[key]
                    work.cancel()
        await asyncio.gather(*ending, return_exceptions=True)
        if ending:
            self._changed()
