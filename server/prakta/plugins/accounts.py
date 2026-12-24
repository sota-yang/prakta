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

#: Signs in and saves what it gives; the text says how it went.
Run = Callable[[prakta_sdk.ShowLink], Awaitable[tuple[bool, str]]]


@dataclass(slots=True)
class SignIn:
    """One sign-in, from its start until somebody starts another."""

    state: Literal["starting", "waiting", "done", "failed"] = "starting"
    url: str = ""
    #: What to confirm at ``url`` while waiting; how it went after.
    text: str = ""
    #: Epoch seconds.
    expires_at: float = 0.0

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

    def __init__(self) -> None:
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
            waits = asyncio.create_task(shown.wait())
            await asyncio.wait(
                {work, waits}, timeout=SHOW_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
            )
            waits.cancel()
        return self._last[key]

    async def _follow(self, made: SignIn, run: Run, shown: asyncio.Event) -> None:
        def show(url: str, *, text: str = "", seconds: float = 600) -> None:
            made.state, made.url, made.text = "waiting", url, text
            made.expires_at = time.time() + seconds
            shown.set()

        try:
            ok, text = await asyncio.wait_for(run(show), SIGN_IN_TIMEOUT)
        except TimeoutError:
            ok, text = False, "等待确认超时"
        made.state, made.text = "done" if ok else "failed", text

    async def close(self) -> None:
        """Give up those under way."""
        for work in self._work.values():
            work.cancel()
        await asyncio.gather(*self._work.values(), return_exceptions=True)
