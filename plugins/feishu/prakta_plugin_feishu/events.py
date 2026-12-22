"""Receiving events over Feishu's long connection (WebSocket), via lark-oapi.

The long connection needs no public address: the app connects out. lark-oapi's
WebSocket client blocks and runs on an event loop stored in its module, so
it gets a thread and a loop of its own here; events hop to the caller's loop.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import threading
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

from .api import DOMAINS

log = logging.getLogger("prakta_plugin_feishu")

MESSAGE_EVENT = "im.message.receive_v1"
CARD_ACTION_EVENT = "card.action.trigger"
EventHandler = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class EventSource(Protocol):
    """Delivers raw event payloads (``{"schema", "header", "event"}``) until
    ``stop`` is set; tests pass a fake."""

    async def run(self, on_event: EventHandler, stop: asyncio.Event) -> None: ...


def dispatcher(handle: Callable[[dict[str, Any]], None]) -> Any:
    """A lark-oapi dispatcher calling ``handle`` with each message event as a dict."""
    import lark_oapi as lark

    def on_message(data: Any) -> None:
        handle(json.loads(lark.JSON.marshal(data) or "{}"))

    builder = lark.EventDispatcherHandler.builder("", "").register_p2_customized_event(
        MESSAGE_EVENT, on_message
    )

    # Card callbacks use the callback-processor map, not customized events.
    # The platform ack is immediate; ask settlement continues on our loop.
    register_card = getattr(builder, "register_p2_card_action_trigger", None)
    if register_card is not None:

        def on_card(data: Any) -> Any:
            payload = json.loads(lark.JSON.marshal(data) or "{}")
            handle(payload)
            from lark_oapi.event.callback.model.p2_card_action_trigger import (
                P2CardActionTriggerResponse,
            )

            return P2CardActionTriggerResponse({"toast": {"type": "info", "content": "已收到"}})

        builder = register_card(on_card)
    return builder.build()


class LongConnection:
    def __init__(self, app_id: str, app_secret: str, *, domain: str = "feishu") -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._domain = DOMAINS.get(domain, domain)

    async def run(self, on_event: EventHandler, stop: asyncio.Event) -> None:
        await asyncio.to_thread(importlib.import_module, "lark_oapi")
        main = asyncio.get_running_loop()
        ended: asyncio.Future[None] = main.create_future()
        started = threading.Event()
        state: dict[str, Any] = {}

        def handle(payload: dict[str, Any]) -> None:
            # Not awaited: the platform's ack must not wait for the agent.
            asyncio.run_coroutine_threadsafe(on_event(payload), main)

        def finish(error: BaseException | None) -> None:
            if not ended.done():
                if error is None:
                    ended.set_result(None)
                else:
                    ended.set_exception(error)

        def worker() -> None:
            import lark_oapi as lark
            from lark_oapi.ws import client as ws_module

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            ws_module.loop = loop
            client = ws_module.Client(
                self._app_id,
                self._app_secret,
                event_handler=dispatcher(handle),
                domain=self._domain,
                log_level=lark.LogLevel.WARNING,
            )
            state.update(loop=loop, client=client)
            started.set()
            error: BaseException | None = None
            try:
                client.start()
            except Exception as e:
                if state.get("stopping"):  # stopping the loop ends start() with an error
                    log.debug("feishu: long connection stopped", exc_info=True)
                else:
                    error = e
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
                main.call_soon_threadsafe(finish, error)

        thread = threading.Thread(target=worker, name="feishu-long-connection", daemon=True)
        thread.start()
        await asyncio.to_thread(started.wait)
        stopped = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({ended, stopped}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopped.cancel()
            if not ended.done():
                state["stopping"] = True
                await asyncio.to_thread(_stop_worker, state["loop"], state["client"])
                await ended
        ended.result()


def _stop_worker(loop: asyncio.AbstractEventLoop, client: Any) -> None:
    # lark-oapi has no public stop; its own channel layer closes the socket
    # through ``_disconnect`` the same way. Schedule it even when the worker
    # loop has not entered run_until_complete yet: the future blocks until the
    # loop runs the disconnect, so a stop arriving during startup still closes
    # the connection instead of only queueing loop.stop() ahead of it.
    disconnect = getattr(client, "_disconnect", None)
    if disconnect is not None:
        try:
            asyncio.run_coroutine_threadsafe(disconnect(), loop).result(timeout=5)
        except Exception:
            log.debug("feishu: closing the long connection failed", exc_info=True)
    try:
        loop.call_soon_threadsafe(loop.stop)
    except RuntimeError:
        # The worker already closed its loop after client.start() returned.
        pass
