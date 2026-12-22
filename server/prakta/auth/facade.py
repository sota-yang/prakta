"""The ``auth`` block: single-owner token, session cookies and the secrets file
(Decisions 11, 12)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from starlette.middleware import Middleware
from starlette.routing import BaseRoute

from prakta import Facade
from prakta.config import secrets_path as default_secrets_path
from prakta.db import Database

from .http import AuthMiddleware, auth_routes
from .secrets_file import SecretsFile, new_token

COOKIE_NAME = "prakta_session"
SESSION_DAYS = 30
OWNER_REF: dict[str, Any] = {"kind": "owner", "id": "owner", "name": "你"}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class PluginSecrets:
    """One plugin's namespace in the secrets file.

    Satisfies :class:`prakta_sdk.SecretAccessor` (``get``/``require``); the
    plugins block also uses ``set``/``delete``/``keys`` for the settings UI.
    """

    def __init__(self, store: SecretsFile, plugin: str) -> None:
        self._store = store
        self.plugin = plugin

    def __repr__(self) -> str:
        return f"PluginSecrets({self.plugin!r})"

    async def get(self, key: str) -> str:
        data = await self._store.read()
        value = data.get("plugins", {}).get(self.plugin, {}).get(key, "")
        return value if isinstance(value, str) else ""

    async def require(self, key: str) -> str:
        value = await self.get(key)
        if not value:
            raise KeyError(f"plugin {self.plugin!r} has no secret {key!r}")
        return value

    async def set(self, key: str, value: str) -> None:
        def change(data: dict[str, Any]) -> None:
            data.setdefault("plugins", {}).setdefault(self.plugin, {})[key] = value

        await self._store.update(change)

    async def delete(self, key: str) -> None:
        def change(data: dict[str, Any]) -> None:
            plugin = data.get("plugins", {}).get(self.plugin)
            if isinstance(plugin, dict):
                plugin.pop(key, None)
                if not plugin:
                    data["plugins"].pop(self.plugin, None)

        await self._store.update(change)

    async def keys(self) -> list[str]:
        """Names of the secrets that are set (never their values)."""
        data = await self._store.read()
        plugin = data.get("plugins", {}).get(self.plugin, {})
        return sorted(k for k, v in plugin.items() if isinstance(v, str) and v)


class Auth(Facade):
    """Owns the owner token, the HttpOnly session cookie and the secrets file.

    Invariants:

    * The first start creates a random token in the ``0600`` secrets file
      outside the data dir; the token is shown to the owner once.
    * ``/api`` accepts the session cookie or ``Authorization: Bearer``;
      ``/api/live`` accepts the cookie only (:meth:`middleware`).
    * Session ids are opaque random values; only their SHA-256 is stored.
    * Secret values are never logged, repr'd or returned to the shell;
      plugins reach theirs through :meth:`plugin_secrets`.
    """

    dependencies = (Database,)

    def __init__(self, db: Database, *, secrets_path: Path | None = None) -> None:
        self.db = db
        self.secrets_path = secrets_path or default_secrets_path()
        self._store = SecretsFile(self.secrets_path)

    # -- owner token -----------------------------------------------------

    async def initialize(self) -> str | None:
        """Create the secrets file and owner token on first start.

        Idempotent; returns the token only when this call created it (the
        one time ``prakta serve`` prints it).
        """
        return await self._store.ensure()

    async def token(self) -> str:
        """The owner token (``prakta token``); created when missing."""
        await self._store.ensure()
        data = await self._store.read()
        return str(data["owner_token"])

    async def rotate_token(self) -> str:
        """Replace the owner token and end every session."""
        token = new_token()

        def change(data: dict[str, Any]) -> None:
            data["owner_token"] = token

        await self._store.update(change)
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.auth_sessions")
        return token

    async def verify_token(self, token: str) -> bool:
        """Constant-time check of the owner token."""
        if not token:
            return False
        data = await self._store.read()
        expected = data.get("owner_token")
        if not isinstance(expected, str) or not expected:
            return False
        return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))

    # -- sessions --------------------------------------------------------

    async def login(self, token: str) -> str | None:
        """Trade the owner token for a new session id (the cookie value).

        Returns ``None`` when the token is wrong.
        """
        if not await self.verify_token(token):
            return None
        session_id = secrets.token_urlsafe(32)
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.auth_sessions WHERE expires_at <= now()")
            await conn.execute(
                "INSERT INTO prakta.auth_sessions (id_hash, expires_at) "
                "VALUES (%s, now() + make_interval(days => %s))",
                (_hash(session_id), SESSION_DAYS),
            )
        return session_id

    async def logout(self, session_id: str) -> None:
        """End one session; unknown ids are ignored."""
        if not session_id:
            return
        async with self.db.transaction() as conn:
            await conn.execute(
                "DELETE FROM prakta.auth_sessions WHERE id_hash = %s", (_hash(session_id),)
            )

    async def verify_session(self, session_id: str) -> bool:
        """Whether a cookie value names a live session."""
        if not session_id:
            return False
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT 1 FROM prakta.auth_sessions WHERE id_hash = %s AND expires_at > now()",
                (_hash(session_id),),
            )
            found = await cursor.fetchone()
        return found is not None

    async def authenticate(self, *, cookie: str | None, authorization: str | None) -> bool:
        """The ``/api`` rule: a live session cookie or the bearer owner token."""
        if cookie and await self.verify_session(cookie):
            return True
        if authorization:
            scheme, _, value = authorization.partition(" ")
            if scheme.lower() == "bearer" and await self.verify_token(value.strip()):
                return True
        return False

    def cookie_name(self) -> str:
        return COOKIE_NAME

    def cookie_attributes(self, *, https: bool) -> dict[str, Any]:
        """Starlette ``set_cookie`` keyword arguments for the session cookie."""
        return {
            "max_age": SESSION_DAYS * 24 * 3600,
            "path": "/",
            "httponly": True,
            "samesite": "strict",
            "secure": https,
        }

    def owner(self) -> dict[str, Any]:
        """The owner's ActorRef as ``AuthSession.owner`` carries it."""
        return dict(OWNER_REF)

    # -- secrets ---------------------------------------------------------

    def plugin_secrets(self, plugin: str) -> PluginSecrets:
        """The secrets accessor for one plugin's namespace."""
        return PluginSecrets(self._store, plugin)

    async def provider_key(self, provider_id: str) -> str:
        """A model provider's API key, or ``""``."""
        data = await self._store.read()
        value = data.get("providers", {}).get(provider_id, "")
        return value if isinstance(value, str) else ""

    async def set_provider_key(self, provider_id: str, key: str) -> None:
        def change(data: dict[str, Any]) -> None:
            data.setdefault("providers", {})[provider_id] = key

        await self._store.update(change)

    async def delete_provider_key(self, provider_id: str) -> None:
        def change(data: dict[str, Any]) -> None:
            data.get("providers", {}).pop(provider_id, None)

        await self._store.update(change)

    # -- HTTP ------------------------------------------------------------

    def middleware(self, *, open_paths: Sequence[str] = ()) -> Middleware:
        """The Starlette middleware guarding ``/api``.

        ``/api/auth/*`` and ``/api/health`` are always open; ``open_paths``
        adds exact paths, or prefixes ending in ``/``, that authenticate
        themselves (e.g. the machine daemon socket with its join token).
        """
        return Middleware(AuthMiddleware, auth=self, open_paths=tuple(open_paths))

    def routes(self) -> list[BaseRoute]:
        """``POST /api/auth/login``, ``POST /api/auth/logout``,
        ``GET /api/auth/session`` and ``GET /api/health``."""
        return auth_routes(self)
