"""The ``memories`` block: what each Bot remembers.

The memories are files of the agents block (``agents/<id>/memory``); this
block reads them, changes them for the owner together with their index line,
and records which conversation used or wrote which one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import prakta_sdk
from prakta import Facade
from prakta.agents import Agents
from prakta.db import Database
from prakta.live import Live
from prakta.noeta_host import MemoryUse, NoetaHost
from prakta.routing import Routing

from . import files, store
from .files import Memory

log = logging.getLogger("prakta.memories")

#: The live topic; its data names the Bot and, for a use, the conversation.
TOPIC = "memories"
#: A memory neither used nor changed for this long is offered to be forgotten.
UNUSED_AFTER_DAYS = 90


class Memories(Facade):
    """Invariants:

    * A memory's file and its line in ``MEMORY.md`` change in one commit.
    * A conversation a plugin's job talks in counts as no use: the daily tidy
      reads every memory, which says nothing about their being needed.
    """

    dependencies = (Database, NoetaHost, Agents, Routing, Live)

    def __init__(
        self, db: Database, noeta_host: NoetaHost, agents: Agents, routing: Routing, live: Live
    ) -> None:
        self.db = db
        self.agents = agents
        self.routing = routing
        self.live = live
        self._lock = asyncio.Lock()
        noeta_host.register_memory_use(self.on_use)

    # -------------------------------------------------------------- reading

    async def list(self, agent_id: str, *, query: str = "") -> dict[str, Any]:
        """A Bot's memories, the latest changed first; with ``query``, those
        holding each of its words, with the line that does."""
        found = await self._read(agent_id)
        async with self.db.connection() as conn:
            used = await store.last_used(conn, agent_id)
        words = query.casefold().split()
        items = []
        for memory in found:
            line = files.matching_line(memory, words) if words else None
            if words and line is None:
                continue
            items.append({**_view(memory, found, used.get(memory.file)), "match": line})
        return {
            "items": items,
            "total": len(found),
            "unused_after_days": UNUSED_AFTER_DAYS,
            "path": str(self.agents.agent_dir(agent_id) / "memory"),
        }

    async def get(self, agent_id: str, file: str) -> dict[str, Any]:
        """One memory with its text and the conversations that used or wrote
        it (``uses``, the latest first)."""
        found = await self._read(agent_id)
        memory = _named(found, file)
        async with self.db.connection() as conn:
            uses = await store.of_file(conn, agent_id, file)
        used = max((u["at"] for u in uses if u["how"] == "used"), default=None)
        return {
            **_view(memory, found, used),
            "text": memory.text,
            "path": str(self.agents.agent_dir(agent_id) / "memory" / file),
            "uses": [
                {"session_id": u["session_id"], "how": u["how"], "at": u["at"].isoformat()}
                for u in uses
            ],
        }

    async def of_session(self, session_id: str) -> list[dict[str, Any]]:
        """The memories a conversation used or wrote that are still there."""
        async with self.db.connection() as conn:
            rows = await store.of_session(conn, session_id)
            used = {a: await store.last_used(conn, a) for a in {r["agent_id"] for r in rows}}
        found = {}
        for agent_id in used:
            try:
                found[agent_id] = await self._read(agent_id)
            except KeyError:
                found[agent_id] = []
        out = []
        for row in rows:
            there = found[row["agent_id"]]
            memory = next((m for m in there if m.file == row["file"]), None)
            if memory is not None:
                view = _view(memory, there, used[row["agent_id"]].get(memory.file))
                out.append(
                    {
                        **view,
                        "agent_id": row["agent_id"],
                        "used": row["used"],
                        "written": row["written"],
                    }
                )
        return out

    async def bots(self) -> list[prakta_sdk.BotInfo]:
        """The Bots a plugin's job may message: not the paused ones."""
        out = []
        for agent in await self.agents.list_agents():
            if agent.paused:
                continue
            found = await self._read(agent.id)
            out.append(
                prakta_sdk.BotInfo(
                    id=agent.id,
                    name=agent.name,
                    main=agent.is_owner_assistant,
                    memories=len(found),
                    memories_changed_at=max((m.updated_at for m in found), default=0.0),
                )
            )
        return out

    # ------------------------------------------------------------- changing

    async def create(
        self, agent_id: str, text: str, *, title: str = "", folder: str = "", kind: str = ""
    ) -> dict[str, Any]:
        """A memory the owner writes. Raises ``ValueError`` without a text."""
        text = _said(text)
        about = files.about_of(text)
        title = " ".join(title.split()) or about
        async with self._lock:
            found = await self._read(agent_id)
            name = files.name_for(title, {m.file for m in found})
            head = files.with_metadata(
                {"name": name, "description": about}, type=kind or "user", folder=folder.strip()
            )
            file = f"{name}.md"
            await self._write(agent_id, {file: files.render(head, text)}, {file: (title, about)})
        await self._changed(agent_id)
        return await self.get(agent_id, file)

    async def update(
        self,
        agent_id: str,
        file: str,
        *,
        title: str | None = None,
        text: str | None = None,
        folder: str | None = None,
    ) -> dict[str, Any]:
        """Correct a memory; what is not given stays. A new text also changes
        the line the Bot has in front of it in every conversation."""
        async with self._lock:
            memory = _named(await self._read(agent_id), file)
            head = dict(memory.head) or {"name": file.removesuffix(".md")}
            about = memory.about
            if text is not None and _said(text) != memory.text:
                about = files.about_of(text)
                head["description"] = about
            if folder is not None:
                head = files.with_metadata(head, folder=folder.strip())
            title = " ".join(title.split()) if title else ""
            if not title:
                title = memory.title if memory.title != memory.about else about
            body = memory.text if text is None else _said(text)
            await self._write(agent_id, {file: files.render(head, body)}, {file: (title, about)})
        await self._changed(agent_id)
        return await self.get(agent_id, file)

    async def forget(self, agent_id: str, names: Collection[str]) -> int:
        """Delete memories; those already gone are skipped. Returns how many."""
        async with self._lock:
            count = await self._forget(agent_id, set(names))
        await self._changed(agent_id)
        return count

    async def keep(self, agent_id: str, file: str) -> dict[str, Any]:
        """Settle a contradiction: ``file`` holds, the memories it contradicts
        go. Raises ``ValueError`` when it contradicts none."""
        async with self._lock:
            found = await self._read(agent_id)
            memory = _named(found, file)
            others = {m.file for m in found if m is not memory and _contradict(memory, m)}
            if not others:
                raise ValueError(f"{file} contradicts no other memory")
            await self._forget(agent_id, others)
        await self._changed(agent_id)
        return await self.get(agent_id, file)

    async def _forget(self, agent_id: str, names: set[str]) -> int:
        found = await self._read(agent_id)
        gone = [m for m in found if m.file in names]
        if not gone:
            return 0
        changes: dict[str, str | None] = {m.file: None for m in gone}
        for memory in found:
            if memory not in gone and any(memory.contradicts in m.names for m in gone):
                head = files.with_metadata(memory.head, contradicts=None)
                changes[memory.file] = files.render(head, memory.text)
        await self._write(agent_id, changes, {})
        async with self.db.transaction() as conn:
            await store.forget(conn, agent_id, [m.file for m in gone])
        return len(gone)

    async def _write(
        self, agent_id: str, changes: dict[str, str | None], lines: dict[str, tuple[str, str]]
    ) -> None:
        directory = f"agents/{agent_id}/memory"
        try:
            index = before = await self.agents.read_file(f"{directory}/{files.INDEX}")
        except KeyError:
            index = before = ""
        for file, (title, about) in lines.items():
            index = files.index_with(index, file, title, about)
        gone = {file for file, content in changes.items() if content is None}
        index = files.index_without(index, gone) if gone else index
        paths: dict[str, str | None] = {f"{directory}/{f}": c for f, c in changes.items()}
        if index != before:
            paths[f"{directory}/{files.INDEX}"] = index
        verb, named = ("Forget", gone) if gone else ("Remember", set(changes))
        await self.agents.write_files(paths, message=f"{verb} {', '.join(sorted(named))}")

    # ----------------------------------------------------------------- uses

    async def on_use(self, use: MemoryUse) -> None:
        """The runtime's report that a conversation read, was handed or wrote
        memory files."""
        names = [f for f in use.files if files.valid_file(f)]
        if not names:
            return
        try:
            conversation = await self.routing.conversation(use.root_id)
        except KeyError:
            return
        if conversation["place_kind"] == "job" and use.how == "used":
            return
        session_id = str(conversation["id"])
        at = datetime.fromtimestamp(use.at, UTC) if use.at else datetime.now(UTC)
        async with self.db.transaction() as conn:
            await store.note(conn, use.agent_id, names, session_id, use.how, at)
        await self._changed(use.agent_id, session_id)

    async def give_up_agent(self, agent_id: str) -> None:
        async with self.db.transaction() as conn:
            await store.forget(conn, agent_id)

    async def _changed(self, agent_id: str, session_id: str = "") -> None:
        await self.live.publish_now(
            TOPIC, "upsert", {"agent_id": agent_id, "session_id": session_id}
        )

    async def _read(self, agent_id: str) -> Sequence[Memory]:
        if not any(a.id == agent_id for a in await self.agents.list_agents()):
            raise KeyError(f"no agent {agent_id!r}")
        return await asyncio.to_thread(files.read_all, self.agents.agent_dir(agent_id) / "memory")


def _said(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("a memory says something")
    return text


def _named(found: Sequence[Memory], file: str) -> Memory:
    memory = next((m for m in found if m.file == file), None)
    if memory is None:
        raise KeyError(f"no memory {file!r}")
    return memory


def _contradict(one: Memory, other: Memory) -> bool:
    return one.contradicts in other.names or other.contradicts in one.names


def _view(memory: Memory, found: Sequence[Memory], used: datetime | None) -> dict[str, Any]:
    updated = datetime.fromtimestamp(memory.updated_at, UTC)
    needed = max(updated, used) if used else updated
    return {
        "file": memory.file,
        "title": memory.title,
        "about": memory.about,
        "type": memory.kind or None,
        "folder": memory.folder or None,
        "updated_at": updated.isoformat(),
        "last_used_at": used.isoformat() if used else None,
        "unused": needed < datetime.now(UTC) - timedelta(days=UNUSED_AFTER_DAYS),
        "contradicts": [m.file for m in found if m is not memory and _contradict(memory, m)],
    }
