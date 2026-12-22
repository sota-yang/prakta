"""The bundled web channel (Decision 28).

Its inbound side is :meth:`prakta.routing.Routing.owner_message`: the owner
typing in the shell. It has no outside platform: a send is only recorded,
because the shell shows a conversation from its own log.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from prakta_sdk import Channel, OutboundMessage

WEB_CHANNEL = "web"


class WebChannel(Channel):
    name = WEB_CHANNEL

    async def run(self, stop: Any) -> None:
        await (stop.wait() if isinstance(stop, asyncio.Event) else asyncio.Event().wait())

    async def send(self, msg: OutboundMessage) -> str:
        return f"web-{uuid.uuid4().hex[:12]}"
