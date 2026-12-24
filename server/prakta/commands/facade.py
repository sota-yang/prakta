"""Commands block: one table for the command line and the Bots' tools."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from prakta import Facade

from .client import Client
from .table import Here

if TYPE_CHECKING:
    from noeta import Extension


class Commands(Facade):
    """Runs commands over the app itself for the Bots of this server. The
    ``prakta`` command does not go through here: it reaches a running server
    over the network (``prakta.commands.cli``)."""

    def __init__(self) -> None:
        self._app: Any = None
        self._token: Callable[[], Awaitable[str]] | None = None

    def serve(self, app: Any, token: Callable[[], Awaitable[str]]) -> None:
        """Give it the app and the owner's token, once there is one."""
        self._app, self._token = app, token

    def agent_tools_extension(self, is_outsider: Callable[[Any], bool]) -> Extension:
        from .tools import BotTools

        return BotTools(self._here, is_outsider)

    async def _here(self, conversation: str, folder: Path) -> Here:
        if self._app is None or self._token is None:
            raise RuntimeError("commands: no app to run them on")
        token = await self._token()
        http = httpx.AsyncClient(
            transport=httpx.ASGITransport(self._app, raise_app_exceptions=False),
            base_url="http://prakta",
            headers={"Authorization": f"Bearer {token}"},
        )
        return Here(lambda: Client(http), conversation=conversation, folder=folder)
