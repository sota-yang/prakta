"""The ``models`` block: the models there are, the default one and how hard
it thinks."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from noeta.core.types import ModelRequest, SystemPart, user
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from prakta import Facade
from prakta.db import Database
from prakta_sdk import ConnectedModel, SourceModel

from .ranking import suggest
from .sources import (
    STRENGTHS,
    CatalogModel,
    ProviderFactory,
    Source,
    SourceProvider,
    WindowFrom,
    build_provider,
)
from .windows import ASSUMED_WINDOW, listed_window, plan_for

log = logging.getLogger("prakta.models")

#: ``prakta.settings`` keys.
DEFAULT_MODEL = "models.default"
DEFAULT_EFFORT = "models.effort"
#: How hard models think where nobody picked it.
FIRST_EFFORT = "medium"
#: How often the sources are asked again what they have.
REREAD_SECONDS = 3600.0
#: How long a refused strength is not tried again.
REFUSAL_MEMORY = timedelta(days=7)
#: What the owner can say a model takes: fewer tokens hold no work, more are a
#: slip of the finger.
WINDOW_RANGE = (10_000, 10_000_000)
#: Output cap of a one-shot call: room for a reasoning model to think a
#: little before a short answer.
ONE_SHOT_MAX_TOKENS = 1024

ReadSources = Callable[[], Awaitable[Sequence[Source]]]


async def _rows(conn: AsyncConnection[Any], sql: str, params: Any = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql), params)
    return await cursor.fetchall()


class Models(Facade):
    """One list of models over every source.

    Invariants:

    * Which models exist is what the sources say, read again every hour and
      whenever plugins change; the tables keep only what the owner or an
      upstream said about them (usual, how many tokens it takes, the strength
      it stops at).
    * A name two sources share belongs to the first; the other's is
      ``<source>/<name>``.
    * :meth:`provider_for` and :meth:`route` are synchronous (noeta calls
      them off its event loop) and read the list held in memory.
    """

    dependencies = (Database,)

    def __init__(self, db: Database) -> None:
        self.db = db
        self._read: ReadSources | None = None
        self._added: dict[str, Source] = {}
        self._sources: dict[str, Source] = {}
        self._models: dict[str, CatalogModel] = {}
        #: What to start with while the owner picked none.
        self._suggested = ""
        self._usual: set[str] = set()
        self._windows: dict[str, int] = {}
        self._refused: dict[str, tuple[frozenset[str], datetime]] = {}
        self._default: tuple[str, str] = ("", FIRST_EFFORT)
        self._built: dict[str, tuple[Source, Any]] = {}
        self._listeners: list[Callable[[], Awaitable[None]]] = []
        self._rereading: asyncio.Task[None] | None = None
        self._reading = asyncio.Lock()

    # -- sources ---------------------------------------------------------

    def register_sources(self, read: ReadSources) -> None:
        """Ask ``read`` for the sources from the next :meth:`refresh` on."""
        self._read = read

    def add_source(self, source: Source) -> None:
        """A source no plugin brings, from the next :meth:`refresh` on; one
        with its ``id`` is replaced."""
        self._added[source.id] = source

    def on_change(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Call ``callback`` when the list or the defaults changed; a failure
        is logged."""
        self._listeners.append(callback)

    async def start(self) -> None:
        """Load what is known about models, read the sources and keep reading
        them."""
        async with self.db.transaction() as conn:
            marks = await _rows(conn, "SELECT * FROM prakta.model_marks")
            settings = await _rows(
                conn,
                "SELECT key, value FROM prakta.settings WHERE key = ANY(%s)",
                ([DEFAULT_MODEL, DEFAULT_EFFORT],),
            )
        self._usual = {m["model"] for m in marks if m["usual"]}
        self._windows = {m["model"]: m["context_window"] for m in marks if m["context_window"]}
        self._refused = {
            m["model"]: (frozenset(m["refused_efforts"]), m["refused_at"])
            for m in marks
            if m["refused_efforts"]
        }
        saved = {row["key"]: str(row["value"]) for row in settings}
        self._default = (saved.get(DEFAULT_MODEL, ""), saved.get(DEFAULT_EFFORT, FIRST_EFFORT))
        try:
            await self.refresh()
        except Exception:
            # The owner needs a running server to mend a source.
            log.exception("reading the model sources failed")
        self._rereading = asyncio.create_task(self._reread(), name="prakta-models")

    async def stop(self) -> None:
        """Release the connections of every provider built."""
        task, self._rereading = self._rereading, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        built, self._built = self._built, {}
        for _source, provider in built.values():
            with contextlib.suppress(Exception):
                await provider.aclose()

    async def _reread(self) -> None:
        while True:
            await asyncio.sleep(REREAD_SECONDS)
            try:
                await self.refresh()
            except Exception:
                log.exception("reading the model sources failed")

    async def refresh(self) -> None:
        """Ask every source what it has now. A source that does not answer
        keeps the models it had, unless it was asked with something new: an
        address or key the owner took away is used no more."""
        async with self._reading:
            read = [*(await self._read() if self._read is not None else ()), *self._added.values()]
            sources = {}
            for source in read:
                before = self._sources.get(source.id)
                if source.found is None and before is not None and before.given == source.given:
                    source = replace(source, found=before.found)
                sources[source.id] = source
            if sources == self._sources:
                return
            self._sources = sources
            self._list()
        await self._changed()

    def _list(self) -> None:
        models: dict[str, CatalogModel] = {}
        for source in self._sources.values():
            if source.found is None:
                continue
            for model in source.found.models:
                name = model.id if model.id not in models else f"{source.id}/{model.id}"
                window, window_from = self._window_of(name, model)
                plan_for(name, window, source.found.api)
                models[name] = CatalogModel(
                    id=name,
                    name=model.id,
                    source=source.id,
                    title=model.title,
                    context_window=window,
                    window_from=window_from,
                    usual=name in self._usual,
                )
        self._models = models
        self._suggested = suggest(models)

    def _window_of(self, name: str, model: SourceModel) -> tuple[int, WindowFrom | None]:
        # Also under the name of its source, where another one has that here.
        if listed := listed_window(model.id):
            return listed, "list"
        if told := self._windows.get(name):
            return told, "owner"
        # A smaller number is not one of tokens: some give thousands.
        if model.context_window >= WINDOW_RANGE[0]:
            return model.context_window, "source"
        return 0, None

    async def _changed(self) -> None:
        for callback in list(self._listeners):
            try:
                await callback()
            except Exception:
                log.exception("a models change listener failed")

    # -- the list --------------------------------------------------------

    def list_models(self) -> list[CatalogModel]:
        """Every model there is, the owner's usual ones first."""
        return sorted(self._models.values(), key=lambda m: not m.usual)

    async def set_usual(self, model_id: str, usual: bool) -> None:
        """Put a model first in every picker, or back among the rest."""
        if model_id not in self._models:
            raise KeyError(f"no model {model_id!r}")
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.model_marks (model, usual) VALUES (%s, %s) "
                "ON CONFLICT (model) DO UPDATE SET usual = EXCLUDED.usual",
                (model_id, usual),
            )
        (self._usual.add if usual else self._usual.discard)(model_id)
        self._list()
        await self._changed()

    def context_window(self, model_id: str) -> int | None:
        """How many tokens a model takes; ``None`` while nobody says."""
        model = self._models.get(model_id)
        return (model.context_window if model else listed_window(model_id)) or None

    async def set_context_window(self, model_id: str, tokens: int | None) -> None:
        """What the owner says a model takes, from its next call on; ``None``
        takes it back. ``KeyError`` for a model no source has, ``ValueError``
        for one noeta knows and a number that cannot be meant."""
        model = self._models.get(model_id)
        if model is None:
            raise KeyError(f"no model {model_id!r}")
        if model.window_from == "list":
            raise ValueError(f"the context window of {model_id} is known")
        low, high = WINDOW_RANGE
        if tokens is not None and not low <= tokens <= high:
            raise ValueError(f"上下文长度应在 {low} 到 {high} 之间")
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.model_marks (model, context_window) VALUES (%s, %s) "
                "ON CONFLICT (model) DO UPDATE SET context_window = EXCLUDED.context_window",
                (model_id, tokens),
            )
        if tokens is None:
            self._windows.pop(model_id, None)
        else:
            self._windows[model_id] = tokens
        self._list()
        await self._changed()

    async def default_model(self) -> str:
        """The owner's default; while no source has it, the best known one or
        the first of the list. Raises :class:`LookupError` when there is no
        model at all."""
        if self._default[0] in self._models:
            return self._default[0]
        models = self.list_models()
        if not models:
            raise LookupError("no model is connected; add a model source in settings")
        return self._suggested or models[0].id

    @property
    def default_effort(self) -> str:
        return self._default[1]

    async def set_default(self, *, model: str | None = None, effort: str | None = None) -> None:
        """What Bots without their own choice use. ``KeyError`` for a model
        no source has, ``ValueError`` for an unknown strength."""
        if model is not None and model not in self._models:
            raise KeyError(f"no model {model!r}")
        if effort is not None and effort not in STRENGTHS:
            raise ValueError(f"effort must be one of {', '.join(STRENGTHS)}")
        new = (
            self._default[0] if model is None else model,
            self._default[1] if effort is None else effort,
        )
        async with self.db.transaction() as conn:
            for key, value in zip((DEFAULT_MODEL, DEFAULT_EFFORT), new, strict=True):
                await conn.execute(
                    "INSERT INTO prakta.settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                    (key, Jsonb(value)),
                )
        self._default = new
        await self._changed()

    async def config(self) -> dict[str, Any]:
        """``ModelsConfig``: what every picker offers and where it comes from."""
        try:
            default = await self.default_model()
        except LookupError:
            default = ""
        return {
            "default_model": default,
            "default_picked": bool(self._default[0]),
            "suggested_model": self._suggested or default,
            "default_effort": self.default_effort,
            "assumed_context_window": ASSUMED_WINDOW,
            "models": [
                {
                    "id": m.id,
                    "title": m.title or m.id,
                    "source": m.source,
                    "usual": m.usual,
                    "context_window": m.context_window or None,
                    "context_window_from": m.window_from,
                }
                for m in self.list_models()
            ],
            "sources": [
                {
                    "id": s.id,
                    "title": s.title,
                    "plugin_id": s.plugin or None,
                    "icon": s.icon or None,
                    "error": s.error or None,
                    "model_count": sum(m.source == s.id for m in self._models.values()),
                }
                for s in self._sources.values()
            ],
        }

    async def connected(self) -> list[ConnectedModel]:
        """Every model with where it is reached, the default one first."""
        try:
            default = await self.default_model()
        except LookupError:
            return []
        out = []
        for model in sorted(self.list_models(), key=lambda m: m.id != default):
            found = self._sources[model.source].found
            if found is None:
                continue
            out.append(
                ConnectedModel(
                    id=model.id,
                    name=model.name,
                    api=found.api,
                    base_url=found.base_url,
                    api_key=found.api_key,
                    title=model.title,
                    headers=dict(found.headers),
                    context_window=model.context_window if model.window_from == "owner" else 0,
                )
            )
        return out

    # -- noeta -----------------------------------------------------------

    def provider_for(self, model_id: str) -> Any:
        """The noeta Provider serving ``model_id`` (built once per source and
        its settings). Raises :class:`KeyError` when no source has it."""
        model = self._models.get(model_id)
        if model is None:
            raise KeyError(f"no source has the model {model_id!r}")
        source = self._sources[model.source]
        assert source.found is not None
        built = self._built.get(source.id)
        # A longer or shorter list is no reason for new connections.
        if built is None or self._reach(built[0]) != self._reach(source):
            make = source.factory or build_provider
            built = (
                source,
                SourceProvider(
                    make(source.found),
                    name_of=self._name_of,
                    refused_by=self._refused_by,
                    refused=self._remember_refusal,
                ),
            )
            self._built[source.id] = built
        return built[1]

    @staticmethod
    def _reach(source: Source) -> tuple[Any, ...]:
        found = source.found
        assert found is not None
        return (found.api, found.base_url, found.api_key, found.headers, source.factory)

    def _name_of(self, model_id: str) -> str:
        model = self._models.get(model_id)
        return model.name if model is not None else model_id

    def _refused_by(self, model_id: str) -> frozenset[str]:
        """The strengths the model's upstream refused lately."""
        efforts, at = self._refused.get(model_id, (frozenset[str](), datetime.now(UTC)))
        return efforts if datetime.now(UTC) - at < REFUSAL_MEMORY else frozenset()

    async def _remember_refusal(self, model_id: str, efforts: Collection[str]) -> None:
        now = datetime.now(UTC)
        all_refused = self._refused_by(model_id) | set(efforts)
        self._refused[model_id] = (all_refused, now)
        async with self.db.transaction() as conn:
            await conn.execute(
                "INSERT INTO prakta.model_marks (model, refused_efforts, refused_at) "
                "VALUES (%s, %s, %s) ON CONFLICT (model) DO UPDATE SET "
                "refused_efforts = EXCLUDED.refused_efforts, refused_at = EXCLUDED.refused_at",
                (model_id, sorted(all_refused), now),
            )

    async def complete(
        self,
        system: str,
        text: str,
        *,
        model: str = "",
        schema: Mapping[str, Any] | None = None,
        timeout: float = 30.0,
        max_tokens: int = ONE_SHOT_MAX_TOKENS,
    ) -> str:
        """One call to ``model`` (the default one) outside any conversation:
        ``system`` as its instructions, ``text`` as the user turn, ``schema``
        the JSON the answer must match;
        returns the reply's text. Raises :class:`LookupError` when there is
        no model; the provider's errors and ``TimeoutError`` pass through."""
        model = model or await self.default_model()
        request = ModelRequest(
            model=model,
            system=[SystemPart(text=system)],
            messages=[user(text)],
            max_tokens=max_tokens,
            thinking=None,
            output_schema=dict(schema) if schema is not None else None,
        )
        response = await asyncio.wait_for(self.provider_for(model).complete(request), timeout)
        return response.message.text


__all__ = ["CatalogModel", "Models", "ProviderFactory", "Source"]
