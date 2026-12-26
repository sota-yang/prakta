"""Where models come from, and one source as a noeta provider."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Any, Literal, get_args

import msgspec
import noeta
from noeta.backends.providers.openai_compat import OpenAICompatProvider
from noeta.backends.providers.openai_responses import OpenAIResponsesProvider
from noeta.core.errors import ModelError
from noeta.core.types import Effort, ModelRequest, ModelResponse

from prakta_sdk import ModelSource

log = logging.getLogger("prakta.models")

#: How hard a model can be asked to think, lowest first.
STRENGTHS: tuple[Effort, ...] = get_args(Effort)

#: ``factory(source) -> noeta Provider``, instead of the one its ``api`` names.
ProviderFactory = Callable[[ModelSource], Any]


#: Who says how many tokens a model takes: noeta's own list, the owner, or
#: the source.
WindowFrom = Literal["list", "owner", "source"]


@dataclass(frozen=True, slots=True)
class Source:
    """One place models come from, as it describes itself right now;
    ``error`` says why ``found`` is missing, ``given`` changes with what it
    was asked with (address, key)."""

    id: str
    title: str
    plugin: str = ""
    icon: str = ""
    given: str = ""
    found: ModelSource | None = None
    error: str = ""
    factory: ProviderFactory | None = None


@dataclass(frozen=True, slots=True)
class CatalogModel:
    """One model that can be picked. ``id`` is what Bots and tasks keep;
    ``name`` is what the source calls it. ``context_window`` is 0 while
    nobody says how many tokens it takes; ``window_from`` is who does."""

    id: str
    name: str
    source: str
    title: str = ""
    context_window: int = 0
    window_from: WindowFrom | None = None
    usual: bool = False


#: OpenAI's reasoning models, which refuse ``max_tokens``.
_OPENAI_REASONING = ("o1", "o3", "o4", "gpt-5")


class _Chat(OpenAICompatProvider):
    """Sends the two highest strengths as asked; the runtime's own adapter
    sends ``high`` for both. The output limit goes under the name the model
    takes, also once its context window is known (:mod:`.windows`)."""

    def build_body(self, request: ModelRequest) -> dict[str, Any]:
        body = super().build_body(request)
        if "max_tokens" in body and request.model.startswith(_OPENAI_REASONING):
            body["max_completion_tokens"] = body.pop("max_tokens")
        if "reasoning_effort" in body:
            body["reasoning_effort"] = request.effort
        return body


class _Responses(OpenAIResponsesProvider):
    def build_body(self, request: ModelRequest) -> dict[str, Any]:
        body = super().build_body(request)
        if request.effort and request.thinking is not False and "reasoning" in body:
            body["reasoning"] = {**body["reasoning"], "effort": request.effort}
        return body


def build_provider(source: ModelSource) -> Any:
    """The noeta provider speaking to ``source``. Raises ``ValueError`` when
    it cannot be built."""
    headers = dict(source.headers)
    base_url = source.base_url.rstrip("/")
    if source.api == "anthropic":
        return noeta.provider(
            "anthropic", base_url=base_url, api_key=source.api_key, extra_headers=headers
        )
    if not base_url:
        raise ValueError("the source gives no address")
    if source.api == "openai_compat":
        return _Chat(base_url, source.api_key, extra_headers=headers)
    if source.api == "openai_responses":
        endpoint = base_url if base_url.endswith("/responses") else f"{base_url}/responses"
        # The runtime sends the key as `api-key` only, which is Azure's way.
        bearer = {"Authorization": f"Bearer {source.api_key}"}
        return _Responses(endpoint, source.api_key, extra_headers={**bearer, **headers})
    raise ValueError(f"unknown api {source.api!r}")


#: What a refusal of the strength says, and other bad requests do not.
_ABOUT_STRENGTH = re.compile(r"effort|reasoning|thinking", re.IGNORECASE)


class SourceProvider:
    """A source's models under the names Prakta gives them. A strength the
    upstream refuses is asked for again one level lower, and is not sent for
    that model from then on. The levels above it still are: an upstream may
    take the highest and not the one below."""

    def __init__(
        self,
        inner: Any,
        *,
        name_of: Callable[[str], str],
        refused_by: Callable[[str], Collection[str]],
        refused: Callable[[str, Collection[str]], Awaitable[None]],
    ) -> None:
        self._inner = inner
        self._name_of = name_of
        self._refused_by = refused_by
        self._refused = refused
        self.family: str = inner.family
        if hasattr(inner, "complete_whole"):
            self.complete_whole = self._complete_whole
        if hasattr(inner, "count_tokens"):
            self.count_tokens = self._count_tokens

    async def complete(self, request: ModelRequest, on_delta: Any = None) -> ModelResponse:
        return await self._send(request, lambda r: self._inner.complete(r, on_delta))

    async def _complete_whole(self, request: ModelRequest) -> ModelResponse:
        return await self._send(request, self._inner.complete_whole)

    async def _count_tokens(self, model: str, text: str) -> int | None:
        return await self._inner.count_tokens(self._name_of(model), text)

    async def aclose(self) -> None:
        close = getattr(self._inner, "aclose", None)
        if close is not None:
            await close()

    async def _send(
        self, request: ModelRequest, call: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> ModelResponse:
        model = request.model
        known = self._refused_by(model)
        refused: list[str] = []

        def closest(effort: Effort | None) -> Effort | None:
            """The highest level up to ``effort`` nobody refused."""
            while effort and (effort in known or effort in refused):
                level = STRENGTHS.index(effort)
                effort = STRENGTHS[level - 1] if level else None
            return effort

        sent = msgspec.structs.replace(
            request, model=self._name_of(model), effort=closest(request.effort)
        )
        refusal: ModelError | None = None
        while True:
            try:
                response = await call(sent)
            except ModelError as exc:
                about = exc.status in (400, 422) and _ABOUT_STRENGTH.search(f"{exc} {exc.body}")
                if not sent.effort or not about:
                    # A refusal no lower level cures was about something else.
                    raise refusal or exc from None
                refusal = refusal or exc
                refused.append(sent.effort)
                sent = msgspec.structs.replace(sent, effort=closest(sent.effort))
                continue
            if refusal is not None:
                log.info("model %s refuses %s: %s", model, ", ".join(refused), refusal)
                await self._refused(model, refused)
            return response
