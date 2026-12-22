"""A minimal Telegram Bot API client over httpx."""

from __future__ import annotations

import logging
import re
from typing import Any, Protocol

import httpx

API_ROOT = "https://api.telegram.org"
_TOKEN_IN_URL = re.compile(r"/bot[^/\s]+/")


class TelegramError(Exception):
    """A Bot API call answered ``ok: false``."""

    def __init__(self, code: int, description: str, retry_after: float = 0.0) -> None:
        super().__init__(f"{code}: {description}")
        self.code = code
        self.description = description
        self.retry_after = retry_after


class BotApi(Protocol):
    """What the channel calls; tests pass a fake."""

    async def call(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        """Call ``method`` and return its ``result``; raise :class:`TelegramError`
        when the API refuses and :class:`httpx.HTTPError` on transport errors."""
        ...

    async def aclose(self) -> None: ...


class _RedactToken(logging.Filter):
    """httpx logs every request URL at INFO, and the Bot API puts the token
    in the path."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "/bot" in message:
            record.msg, record.args = _TOKEN_IN_URL.sub("/bot<token>/", message), ()
        return True


_redact = _RedactToken()


class HttpBotApi:
    def __init__(
        self,
        token: str,
        *,
        api_root: str = API_ROOT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = f"{api_root.rstrip('/')}/bot{token}/"
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(30.0), transport=transport)
        logging.getLogger("httpx").addFilter(_redact)

    async def call(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        response = await self._http.post(
            self._base + method,
            json=params,
            timeout=httpx.Timeout(timeout) if timeout is not None else httpx.USE_CLIENT_DEFAULT,
        )
        try:
            body = response.json()
        except ValueError:
            # Not raise_for_status(): its message carries the URL, token included.
            raise TelegramError(response.status_code, response.text[:200]) from None
        if not body.get("ok"):
            retry_after = (body.get("parameters") or {}).get("retry_after") or 0
            raise TelegramError(
                int(body.get("error_code") or response.status_code),
                str(body.get("description") or ""),
                float(retry_after),
            )
        return body.get("result")

    async def aclose(self) -> None:
        await self._http.aclose()
