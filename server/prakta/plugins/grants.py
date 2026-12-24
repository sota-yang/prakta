"""What each Bot may use: plugins, their actions, single skills, and its own
values of ``scope: bot`` fields.

Kept in the server's tables rather than in the Bot's files, which it writes
itself. Reads come from memory: the runtime asks while it lists
a Bot's tools."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, cast

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from prakta.db import Database

Mode = Literal["off", "ask", "allow"]
MODES: tuple[Mode, ...] = ("off", "ask", "allow")


async def _rows(conn: AsyncConnection[Any], sql: str) -> list[dict[str, Any]]:
    cursor = conn.cursor(row_factory=dict_row)
    await cursor.execute(cast(Any, sql))
    return await cursor.fetchall()


class Grants:
    """The ``agent_*`` tables of the plugins block, cached whole."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._modes: dict[tuple[str, str, str], Mode] = {}
        self._skills_off: set[tuple[str, str]] = set()
        self._values: dict[tuple[str, str], dict[str, Any]] = {}

    async def load(self) -> None:
        async with self.db.transaction() as conn:
            modes = await _rows(conn, "SELECT * FROM prakta.agent_grants")
            skills = await _rows(conn, "SELECT * FROM prakta.agent_skills_off")
            values = await _rows(conn, "SELECT * FROM prakta.agent_plugin_settings")
        self._modes = {(r["agent_id"], r["plugin"], r["action"]): r["mode"] for r in modes}
        self._skills_off = {(r["agent_id"], r["skill"]) for r in skills}
        self._values = {}
        for r in values:
            self._values.setdefault((r["agent_id"], r["plugin_name"]), {})[r["key"]] = r["value"]

    def uses(self, agent_id: str, plugin: str) -> bool:
        return self._modes.get((agent_id, plugin, "")) != "off"

    def mode(self, agent_id: str, plugin: str, action: str, default: Mode) -> Mode:
        if not self.uses(agent_id, plugin):
            return "off"
        return self._modes.get((agent_id, plugin, action), default)

    def picked(self, agent_id: str, plugin: str, action: str = "") -> Mode | None:
        """What the owner picked, or ``None`` where the default stands."""
        return self._modes.get((agent_id, plugin, action))

    async def set_mode(self, agent_id: str, plugin: str, action: str, mode: Mode | None) -> None:
        """``None`` returns to the default; the plugin as a whole (an empty
        ``action``) is only ever off or at its default."""
        if mode is not None and mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        if not action and mode != "off":
            mode = None
        key = (agent_id, plugin, action)
        async with self.db.transaction() as conn:
            if mode is None:
                await conn.execute(
                    "DELETE FROM prakta.agent_grants "
                    "WHERE agent_id = %s AND plugin = %s AND action = %s",
                    key,
                )
            else:
                await conn.execute(
                    "INSERT INTO prakta.agent_grants (agent_id, plugin, action, mode) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT (agent_id, plugin, action) "
                    "DO UPDATE SET mode = EXCLUDED.mode, updated_at = now()",
                    (*key, mode),
                )
        if mode is None:
            self._modes.pop(key, None)
        else:
            self._modes[key] = mode

    def skills_off(self, agent_id: str) -> set[str]:
        return {skill for agent, skill in self._skills_off if agent == agent_id}

    async def set_skill(self, agent_id: str, skill: str, on: bool) -> None:
        key = (agent_id, skill)
        async with self.db.transaction() as conn:
            if on:
                await conn.execute(
                    "DELETE FROM prakta.agent_skills_off WHERE agent_id = %s AND skill = %s", key
                )
            else:
                await conn.execute(
                    "INSERT INTO prakta.agent_skills_off (agent_id, skill) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    key,
                )
        if on:
            self._skills_off.discard(key)
        else:
            self._skills_off.add(key)

    def values(self, agent_id: str, plugin: str) -> dict[str, Any]:
        return dict(self._values.get((agent_id, plugin), {}))

    async def set_values(self, agent_id: str, plugin: str, values: Mapping[str, Any]) -> None:
        """``None`` gives the Bot the plugin-wide value again."""
        async with self.db.transaction() as conn:
            for key, value in values.items():
                if value is None:
                    await conn.execute(
                        "DELETE FROM prakta.agent_plugin_settings "
                        "WHERE agent_id = %s AND plugin_name = %s AND key = %s",
                        (agent_id, plugin, key),
                    )
                else:
                    await conn.execute(
                        "INSERT INTO prakta.agent_plugin_settings "
                        "(agent_id, plugin_name, key, value) VALUES (%s, %s, %s, %s) "
                        "ON CONFLICT (agent_id, plugin_name, key) "
                        "DO UPDATE SET value = EXCLUDED.value",
                        (agent_id, plugin, key, Jsonb(value)),
                    )
        own = self._values.setdefault((agent_id, plugin), {})
        for key, value in values.items():
            if value is None:
                own.pop(key, None)
            else:
                own[key] = value

    async def copy(self, source: str, target: str) -> None:
        """Give a copied Bot what its original may use."""
        async with self.db.transaction() as conn:
            for table, columns in (
                ("agent_grants", "plugin, action, mode"),
                ("agent_skills_off", "skill"),
                ("agent_plugin_settings", "plugin_name, key, value"),
            ):
                await conn.execute(
                    cast(
                        Any,
                        f"INSERT INTO prakta.{table} (agent_id, {columns}) "
                        f"SELECT %s, {columns} FROM prakta.{table} WHERE agent_id = %s "
                        "ON CONFLICT DO NOTHING",
                    ),
                    (target, source),
                )
        await self.load()

    async def forget(self, agent_id: str) -> None:
        async with self.db.transaction() as conn:
            for table in ("agent_grants", "agent_skills_off", "agent_plugin_settings"):
                await conn.execute(
                    cast(Any, f"DELETE FROM prakta.{table} WHERE agent_id = %s"), (agent_id,)
                )
        await self.load()

    async def forget_plugin(self, plugin: str) -> None:
        """What was said about an uninstalled plugin says nothing about
        another one of its name."""
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM prakta.agent_grants WHERE plugin = %s", (plugin,))
            await conn.execute(
                "DELETE FROM prakta.agent_plugin_settings WHERE plugin_name = %s", (plugin,)
            )
        await self.load()
