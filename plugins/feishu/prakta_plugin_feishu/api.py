"""Feishu / Lark Open Platform calls as the app (tenant token), through lark-oapi.

lark-oapi takes seconds to import and does blocking HTTP, so it is imported
lazily and every call runs in a worker thread.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Protocol

DOMAINS = {"feishu": "https://open.feishu.cn", "lark": "https://open.larksuite.com"}


class FeishuError(Exception):
    """An Open Platform call answered a non-zero ``code``."""

    def __init__(self, code: int, msg: str) -> None:
        super().__init__(f"{code}: {msg}")
        self.code = code
        self.msg = msg


class FeishuApi(Protocol):
    """What the channel calls; tests pass a fake."""

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call ``path`` (``/open-apis/...``) and return the whole JSON body;
        raise :class:`FeishuError` when its ``code`` is not 0."""
        ...


class LarkApi:
    def __init__(self, app_id: str, app_secret: str, *, domain: str = "feishu") -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._domain = DOMAINS.get(domain, domain)
        self._client: Any = None

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._request, method, path, query, body)

    def _request(
        self, method: str, path: str, query: dict[str, str] | None, body: dict[str, Any] | None
    ) -> dict[str, Any]:
        import lark_oapi as lark

        if self._client is None:
            self._client = (
                lark.Client.builder()
                .app_id(self._app_id)
                .app_secret(self._app_secret)
                .domain(self._domain)
                .log_level(lark.LogLevel.WARNING)
                .build()
            )
        builder = (
            lark.BaseRequest.builder()
            .http_method(lark.HttpMethod[method])
            .uri(path)
            .token_types({lark.AccessTokenType.TENANT})
            .queries(list((query or {}).items()))
        )
        if body is not None:
            builder = builder.body(body)
        response = self._client.request(builder.build())
        raw = getattr(response, "raw", None)
        try:
            data = json.loads(raw.content) if raw is not None and raw.content else {}
        except ValueError:
            data = {}
        code = int(data.get("code", response.code or 0) or 0)
        if code != 0:
            raise FeishuError(code, str(data.get("msg") or response.msg or ""))
        return data
