"""The api block's own table: preferences only the web shell sets."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from prakta.db import Database

THEME = "theme"
MOVEMENT = "movement"
HIDDEN_VIEWS = "hidden_views"
DEFAULT_CODER = "default_coder"
FALLBACK_AGENT = "fallback_agent"


async def get(db: Database, key: str) -> Any:
    async with db.transaction() as conn:
        cursor = await conn.execute("SELECT value FROM prakta.api_settings WHERE key = %s", (key,))
        row = await cursor.fetchone()
    return row[0] if row else None


async def put(db: Database, key: str, value: Any) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO prakta.api_settings (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            (key, Jsonb(value)),
        )
