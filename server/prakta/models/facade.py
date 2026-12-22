"""The ``models`` block: providers, the model catalog and the default model."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Any, cast

from noeta.core.types import ModelRequest, SystemPart, user
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from prakta import Facade
from prakta.auth import Auth
from prakta.db import Database

from .catalog import (
    DEFAULT_KIND,
    EFFORTS,
    FACTORY_KINDS,
    CatalogModel,
    ProviderConfig,
    ProviderFactory,
    build_provider,
    check_buildable,
    check_efforts,
    endpoint_field,
    mask_key,
    model_ids,
    slug,
    text_field,
)

log = logging.getLogger("prakta.models")

STATUS_TEXT_LIMIT = 300
#: Output cap of a one-shot call: room for a reasoning model to think a
#: little before a short answer.
ONE_SHOT_MAX_TOKENS = 1024


async def _rows(conn: AsyncConnection[Any], sql: str, params: Any = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql), params)
    return await cursor.fetchall()


class Models(Facade):
    """Owns providers and the model catalog.

    Invariants:

    * Provider API keys live in the secrets file through :class:`Auth`;
      ``providers.secret_key`` names the entry, responses only mask it.
    * At most one model carries the default flag; without one the first
      enabled model is the default.
    * :meth:`provider_for` and :meth:`route` are synchronous (noeta calls
      them off its event loop) and read an in-memory copy of the catalog
      that :meth:`start` loads and every write here refreshes.
    """

    dependencies = (Database, Auth)

    def __init__(self, db: Database, auth: Auth) -> None:
        self.db = db
        self.auth = auth
        self._factories: dict[str, ProviderFactory] = {}
        self._providers: dict[str, ProviderConfig] | None = None
        self._models: dict[str, CatalogModel] = {}
        self._built: dict[str, tuple[ProviderConfig, Any]] = {}
        self._listeners: list[Callable[[], Awaitable[None]]] = []
        self._started = False

    async def start(self) -> None:
        """Load the catalog for :meth:`provider_for`."""
        await self._reload()
        self._started = True

    def on_change(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Call ``callback`` after a provider or model write (the default
        model may have changed); a failure is logged."""
        self._listeners.append(callback)

    async def stop(self) -> None:
        """Release the connections of every provider built."""
        built, self._built = self._built, {}
        for _config, provider in built.values():
            close = getattr(provider, "aclose", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    await close()

    def register_provider_factory(self, kind: str, factory: ProviderFactory) -> None:
        """Serve providers of ``kind`` (``scripted`` / ``other``) with
        ``factory(base_url=…, api_key=…)`` instead of noeta's built-ins."""
        if kind not in FACTORY_KINDS:
            raise ValueError(f"a factory kind must be one of {list(FACTORY_KINDS)}")
        self._factories[kind] = factory

    # -- providers -------------------------------------------------------

    async def list_providers(self) -> list[dict[str, Any]]:
        """Every provider as ``ModelProvider``; keys only masked."""
        async with self.db.transaction() as conn:
            providers = await _rows(conn, "SELECT * FROM prakta.providers ORDER BY created_at, id")
            models = await _rows(
                conn, "SELECT id, provider_id FROM prakta.models ORDER BY created_at, id"
            )
        return [await self._provider_out(row, models) for row in providers]

    async def get_provider(self, provider_id: str) -> dict[str, Any]:
        for provider in await self.list_providers():
            if provider["id"] == provider_id:
                return provider
        raise KeyError(f"no provider {provider_id!r}")

    async def create_provider(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Add a provider from a ``ProviderCreate`` body; ``ValueError`` when invalid."""
        name = text_field(body, "name", required=True) or ""
        kind = text_field(body, "kind") or DEFAULT_KIND
        endpoint = endpoint_field(body) or ""
        api_key = text_field(body, "api_key") or ""
        models = model_ids(body) or []
        check_buildable(kind, endpoint, api_key, self._factories)
        async with self.db.transaction() as conn:
            provider_id = await self._free_id(conn, slug(name))
            await conn.execute(
                "INSERT INTO prakta.providers (id, name, family, base_url, secret_key) "
                "VALUES (%s, %s, %s, %s, %s)",
                (provider_id, name, kind, endpoint, provider_id if api_key else ""),
            )
            await self._attach_models(conn, provider_id, models, replace=False)
        if api_key:
            await self.auth.set_provider_key(provider_id, api_key)
        await self._reload()
        return await self.get_provider(provider_id)

    async def update_provider(self, provider_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Apply a ``ProviderUpdate``. An empty ``api_key`` removes the key."""
        name = text_field(body, "name")
        if name == "":
            raise ValueError("name must not be empty")
        kind = text_field(body, "kind")
        endpoint = endpoint_field(body)
        api_key = text_field(body, "api_key")
        enabled = body.get("enabled")
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        models = model_ids(body)
        async with self.db.transaction() as conn:
            found = await _rows(
                conn, "SELECT * FROM prakta.providers WHERE id = %s FOR UPDATE", (provider_id,)
            )
            if not found:
                raise KeyError(f"no provider {provider_id!r}")
            row = found[0]
            key = await self.auth.provider_key(provider_id) if api_key is None else api_key
            new_kind = kind if kind is not None else row["family"]
            new_endpoint = endpoint if endpoint is not None else row["base_url"]
            check_buildable(new_kind, new_endpoint, key, self._factories)
            await conn.execute(
                "UPDATE prakta.providers SET name = %s, family = %s, base_url = %s, "
                "enabled = %s, secret_key = %s WHERE id = %s",
                (
                    name if name is not None else row["name"],
                    new_kind,
                    new_endpoint,
                    enabled if enabled is not None else row["enabled"],
                    provider_id if key else "",
                    provider_id,
                ),
            )
            if models is not None:
                await self._attach_models(conn, provider_id, models, replace=True)
        if api_key:
            await self.auth.set_provider_key(provider_id, api_key)
        elif api_key == "":
            await self.auth.delete_provider_key(provider_id)
        await self._reload()
        return await self.get_provider(provider_id)

    async def delete_provider(self, provider_id: str) -> None:
        """Delete a provider, its models and its key."""
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.models WHERE provider_id = %s", (provider_id,))
            cursor = await conn.execute(
                "DELETE FROM prakta.providers WHERE id = %s", (provider_id,)
            )
            if cursor.rowcount == 0:
                raise KeyError(f"no provider {provider_id!r}")
        await self.auth.delete_provider_key(provider_id)
        await self._reload()

    # -- models ----------------------------------------------------------

    async def list_models(self, *, enabled_only: bool = True) -> list[CatalogModel]:
        """Catalog models; ``enabled_only`` also drops those of disabled providers."""
        sql = (
            "SELECT m.*, p.enabled AS provider_enabled FROM prakta.models m "
            "LEFT JOIN prakta.providers p ON p.id = m.provider_id "
        )
        if enabled_only:
            sql += "WHERE m.enabled AND p.enabled "
        async with self.db.transaction() as conn:
            rows = await _rows(conn, sql + "ORDER BY m.created_at, m.id")
        return [self._model_of(row) for row in rows]

    async def upsert_model(
        self,
        model_id: str,
        *,
        provider_id: str,
        name: str = "",
        efforts: Sequence[str] = (),
        context_window: int = 0,
        enabled: bool = True,
    ) -> CatalogModel:
        """Create or update one catalog model (the default flag is separate)."""
        model_id = model_id.strip()
        if not model_id:
            raise ValueError("a model id must not be empty")
        levels = check_efforts(tuple(efforts))
        async with self.db.transaction() as conn:
            if not await _rows(
                conn, "SELECT 1 FROM prakta.providers WHERE id = %s", (provider_id,)
            ):
                raise ValueError(f"no provider {provider_id!r}")
            rows = await _rows(
                conn,
                "INSERT INTO prakta.models "
                "(id, provider_id, name, effort_levels, context_window, enabled) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET provider_id = EXCLUDED.provider_id, "
                "name = EXCLUDED.name, effort_levels = EXCLUDED.effort_levels, "
                "context_window = EXCLUDED.context_window, enabled = EXCLUDED.enabled "
                "RETURNING *",
                (model_id, provider_id, name, Jsonb(list(levels)), context_window, enabled),
            )
        await self._reload()
        return self._model_of(rows[0])

    async def delete_model(self, model_id: str) -> None:
        async with self.db.transaction() as conn:
            cursor = await conn.execute("DELETE FROM prakta.models WHERE id = %s", (model_id,))
            if cursor.rowcount == 0:
                raise KeyError(f"no model {model_id!r}")
        await self._reload()

    async def default_model(self) -> str:
        """The flagged default, else the first enabled model.

        Raises :class:`LookupError` when no model is configured.
        """
        models = await self.list_models()
        for model in models:
            if model.is_default:
                return model.id
        if not models:
            raise LookupError("no model is configured; add a provider and a model in settings")
        return models[0].id

    async def set_default_model(self, model_id: str) -> None:
        """Flag ``model_id`` as the default; ``KeyError`` unless it is enabled."""
        if model_id not in {m.id for m in await self.list_models()}:
            raise KeyError(f"no enabled model {model_id!r}")
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.models SET is_default = FALSE WHERE is_default AND id <> %s",
                (model_id,),
            )
            await conn.execute(
                "UPDATE prakta.models SET is_default = TRUE WHERE id = %s", (model_id,)
            )
        await self._reload()

    async def resolve_model(self, agent_model: str | None) -> str:
        """An agent's ``model`` header when it names one, else the default."""
        if agent_model and agent_model.strip() and agent_model.strip() != "inherit":
            return agent_model.strip()
        return await self.default_model()

    async def config(
        self, worker_model_choices: Mapping[str, Iterable[str]] | None = None
    ) -> dict[str, Any]:
        """``ModelsConfig``. Worker choices come from the workers block (the
        caller), which this block cannot depend on."""
        models = await self.list_models()
        try:
            default = await self.default_model()
        except LookupError:
            default = ""
        efforts = [e for e in EFFORTS if any(e in m.efforts for m in models)]
        return {
            "default_model": default,
            "agent_model_choices": [m.id for m in models],
            "worker_model_choices": {
                worker: list(choices) for worker, choices in (worker_model_choices or {}).items()
            },
            "effort_choices": efforts or list(EFFORTS),
            "providers": await self.list_providers(),
        }

    # -- noeta -----------------------------------------------------------

    def provider_for(self, model_id: str) -> Any:
        """The noeta Provider serving ``model_id`` (built once per settings).

        Raises :class:`KeyError` for a model that is unknown, disabled or
        whose provider is disabled.
        """
        config = self._config_for(model_id)
        built = self._built.get(config.id)
        if built is None or built[0] != config:
            built = (config, build_provider(config, self._factories))
            self._built[config.id] = built
        return built[1]

    async def complete(
        self,
        system: str,
        text: str,
        *,
        schema: Mapping[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> str:
        """One call to the default model outside any conversation: ``system``
        as its instructions, ``text`` as the user turn, ``schema`` the JSON
        the answer must match; returns the reply's text. Raises
        :class:`LookupError` when no model is configured; the provider's
        errors and ``TimeoutError`` pass through."""
        model = await self.default_model()
        request = ModelRequest(
            model=model,
            system=[SystemPart(text=system)],
            messages=[user(text)],
            max_tokens=ONE_SHOT_MAX_TOKENS,
            thinking=None,
            output_schema=dict(schema) if schema is not None else None,
        )
        response = await asyncio.wait_for(self.provider_for(model).complete(request), timeout)
        return response.message.text

    def route(self, model_id: str) -> dict[str, Any] | None:
        """What a noeta task records with its model (``MODEL_ROUTE``): the
        provider id and known limits. Never carries the key."""
        model = self._models.get(model_id)
        if model is None or model.provider_id is None:
            return None
        route: dict[str, Any] = {"model": model_id, "provider": model.provider_id}
        if model.context_window:
            route["context_window"] = model.context_window
        return route

    async def record_failure(self, model_id: str, error: str, status: int | None = None) -> None:
        """Mark the model's provider ``error`` (shown in settings)."""
        text = f"{status}: {error}" if status is not None else error
        await self._set_status(model_id, "error", text[:STATUS_TEXT_LIMIT])

    async def record_success(self, model_id: str) -> None:
        """Mark the model's provider ``ok`` after a successful call."""
        await self._set_status(model_id, "ok", "")

    # -- internals -------------------------------------------------------

    def _config_for(self, model_id: str) -> ProviderConfig:
        if self._providers is None:
            raise RuntimeError("Models.start() has not run")
        model = self._models.get(model_id)
        if model is None or not model.enabled:
            raise KeyError(f"model {model_id!r} is not in the catalog")
        config = self._providers.get(model.provider_id or "")
        if config is None or not config.enabled:
            raise KeyError(f"model {model_id!r} has no enabled provider")
        return config

    async def _reload(self) -> None:
        async with self.db.transaction() as conn:
            providers = await _rows(
                conn, "SELECT id, family, base_url, enabled FROM prakta.providers"
            )
            models = await _rows(conn, "SELECT * FROM prakta.models")
        configs = {}
        for row in providers:
            configs[row["id"]] = ProviderConfig(
                id=row["id"],
                kind=row["family"],
                base_url=row["base_url"],
                enabled=row["enabled"],
                api_key=await self.auth.provider_key(row["id"]),
            )
        self._providers = configs
        self._models = {row["id"]: self._model_of(row) for row in models}
        for provider_id in set(self._built) - set(configs):
            del self._built[provider_id]
        if self._started:
            for callback in list(self._listeners):
                try:
                    await callback()
                except Exception:
                    log.exception("a models change listener failed")

    async def _provider_out(
        self, row: dict[str, Any], models: list[dict[str, Any]]
    ) -> dict[str, Any]:
        own = [m["id"] for m in models if m["provider_id"] == row["id"]]
        settings = row["settings"] or {}
        return {
            "id": row["id"],
            "name": row["name"],
            "kind": row["family"],
            "endpoint": row["base_url"] or None,
            "key_masked": mask_key(await self.auth.provider_key(row["id"])),
            "enabled": row["enabled"],
            "status": settings.get("status", "unknown"),
            "status_text": settings.get("status_text", ""),
            "models": own,
            "model_count": len(own),
        }

    @staticmethod
    def _model_of(row: dict[str, Any]) -> CatalogModel:
        return CatalogModel(
            id=row["id"],
            provider_id=row["provider_id"],
            name=row["name"],
            efforts=tuple(row["effort_levels"] or ()),
            context_window=row["context_window"],
            enabled=row["enabled"],
            is_default=row["is_default"],
        )

    @staticmethod
    async def _free_id(conn: AsyncConnection[Any], base: str) -> str:
        taken = {
            row["id"]
            for row in await _rows(
                conn,
                "SELECT id FROM prakta.providers WHERE id = %s OR id LIKE %s",
                (base, f"{base}-%"),
            )
        }
        candidate, n = base, 2
        while candidate in taken:
            candidate, n = f"{base}-{n}", n + 1
        return candidate

    @staticmethod
    async def _attach_models(
        conn: AsyncConnection[Any], provider_id: str, models: list[str], *, replace: bool
    ) -> None:
        for model_id in models:
            await conn.execute(
                "INSERT INTO prakta.models (id, provider_id) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET provider_id = EXCLUDED.provider_id",
                (model_id, provider_id),
            )
        if replace:
            await conn.execute(
                "DELETE FROM prakta.models WHERE provider_id = %s AND NOT (id = ANY(%s))",
                (provider_id, models),
            )

    async def _set_status(self, model_id: str, status: str, text: str) -> None:
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.providers SET settings = settings || %s "
                "WHERE id = (SELECT provider_id FROM prakta.models WHERE id = %s) "
                "AND (settings->>'status' IS DISTINCT FROM %s "
                "OR settings->>'status_text' IS DISTINCT FROM %s)",
                (Jsonb({"status": status, "status_text": text}), model_id, status, text),
            )
