"""The ``outputs`` block: files a task hands to the owner, with versions."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import uuid
import weakref
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import prakta_sdk
from prakta import Facade, config
from prakta.db import Database
from prakta.live import Live
from prakta.machines import MachineError, MachineOffline
from prakta.plugins import Plugins
from prakta.projects import ProjectError, Projects
from prakta.routing import Routing
from prakta.workers import Workers

from . import messages, store
from .files import MARKDOWN, MAX_BYTES, OutputFiles, OutputTooLarge, Served, Stored

__all__ = ["KINDS", "MAX_BYTES", "OutputConflict", "OutputTooLarge", "Outputs"]

log = logging.getLogger("prakta.outputs")

KINDS = ("text", "page", "image", "file", "changes")
#: Live topic: ``upsert`` an output, ``remove`` ``{id, session_id}``.
TOPIC = "outputs"
#: Code changes have no row; their id names the Worker session that made them.
CHANGES = "changes-"
FILES = "/files/"

OWNER = {"kind": "owner", "id": "owner"}

Listener = Callable[[str], Awaitable[None]]


class OutputConflict(RuntimeError):
    """Somebody made a newer version meanwhile."""


class Outputs(Facade):
    """What a conversation produced for the owner to look at.

    Invariants:

    * An output belongs to one conversation (a Worker's go to the one that
      started it) or to a Worker session the owner started. Versions count
      up from 1 and are never changed; going back to an older one makes a
      new one of it.
    * A file reaches a browser only over a signed path, which names one
      version and expires. The path is no part of ``/api``: it takes no
      cookie, and what it serves gets an origin of its own (see the route).
    * Comments are kept nowhere: they become one message of the owner in the
      session the output belongs to.
    """

    dependencies = (Database, Live, Routing, Workers, Projects, Plugins)

    def __init__(
        self,
        db: Database,
        live: Live | None,
        routing: Routing,
        workers: Workers,
        projects: Projects,
        plugins: Plugins,
        *,
        data_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.live = live
        self.routing = routing
        self.workers = workers
        self.projects = projects
        self.plugins = plugins
        self.files = OutputFiles((data_dir or config.data_dir()) / "outputs")
        self._listeners: list[Listener] = []
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    def add_listener(self, listener: Listener) -> None:
        """Call ``listener(session_id)`` after that session's outputs changed."""
        self._listeners.append(listener)

    # -- handing over ------------------------------------------------------

    async def add(
        self,
        session_id: str,
        name: str,
        data: AsyncIterable[bytes],
        *,
        title: str = "",
        replaces: str = "",
        folder: bool = False,
    ) -> dict[str, Any]:
        """Hand over a file, or a page with its files (``folder``, a tar), from
        a conversation or a Worker session. ``replaces`` makes it the next
        version of that output. Raises ``KeyError`` for an unknown session or
        output, :class:`OutputTooLarge`, ``ValueError``."""
        home, maker = await self._from(session_id)
        if replaces:
            async with self.db.connection() as conn:
                old = await store.get(conn, replaces)
            if old is None or old["session_id"] != home:
                raise KeyError(f"no output {replaces!r} in {home}")
        output_id = replaces or f"o-{uuid.uuid4().hex[:10]}"
        async with self._lock(output_id):
            version = await self._next(output_id)
            stored = await self.files.receive(output_id, version, name, data, folder=folder)
            async with self.db.transaction() as conn:
                if not replaces:
                    await store.insert(conn, output_id, home, title.strip() or _title(stored))
                elif title.strip():
                    await store.set_title(conn, output_id, title.strip())
                await store.insert_version(
                    conn, _version(output_id, version, stored, maker, made_in=session_id)
                )
        return await self._changed(output_id)

    async def add_from_worker(
        self, session_id: str, path: str, *, title: str = "", replaces: str = ""
    ) -> dict[str, Any]:
        """The same with one file of a Worker's directory, wherever its
        machine is."""
        session = await self.workers.get_session(session_id)
        data = await self.workers.read_file(session_id, path, limit=MAX_BYTES)

        async def chunks() -> AsyncIterator[bytes]:
            yield data

        return await self.add(session["id"], path, chunks(), title=title, replaces=replaces)

    async def _from(self, session_id: str) -> tuple[str, dict[str, str]]:
        """The session outputs handed over in ``session_id`` belong to, and
        who hands them over."""
        try:
            conversation = await self.routing.conversation(session_id)
            return str(conversation["id"]), {"kind": "agent", "id": str(conversation["agent_id"])}
        except KeyError:
            session = await self.workers.get_session(session_id)
            maker = {"kind": "worker", "id": str(session["worker"])}
            return str(session["conversation_id"] or session["id"]), maker

    async def _next(self, output_id: str) -> int:
        async with self.db.connection() as conn:
            made = await store.versions(conn, output_id)
        return made[0]["version"] + 1 if made else 1

    # -- reading -----------------------------------------------------------

    async def of_session(self, session_id: str) -> list[dict[str, Any]]:
        """A session's outputs, the latest changed first, and after them the
        code changes its Workers made."""
        async with self.db.connection() as conn:
            rows = await store.of_sessions(conn, [session_id])
        return [self._view(row) for row in rows] + await self._changes(session_id)

    async def of_sessions(self, session_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """The outputs of many sessions, without code changes."""
        out: dict[str, list[dict[str, Any]]] = {}
        if session_ids:
            async with self.db.connection() as conn:
                for row in await store.of_sessions(conn, session_ids):
                    out.setdefault(str(row["session_id"]), []).append(self._view(row))
        return out

    async def handed_over(self, session_id: str) -> list[store.Row]:
        """Every version of a session's outputs with who made it, oldest
        first, for its timeline."""
        async with self.db.connection() as conn:
            return await store.versions_in(conn, session_id)

    async def get(self, output_id: str) -> dict[str, Any]:
        """One output with its versions, each with a ``url`` that works for an
        hour; raises ``KeyError``."""
        if output_id.startswith(CHANGES):
            return await self._change(output_id)
        async with self.db.connection() as conn:
            row = await store.get(conn, output_id)
            versions = await store.versions(conn, output_id)
        if row is None:
            raise KeyError(f"no output {output_id!r}")
        return {
            **self._view(row),
            "versions": [
                {
                    "version": v["version"],
                    "kind": v["kind"],
                    "name": v["name"],
                    "folder": v["entry"] != v["name"],
                    "size": v["size"],
                    "made_by": v["made_by"],
                    "from_version": v["from_version"],
                    "created_at": v["created_at"].isoformat(),
                    "url": FILES
                    + self.files.signed(output_id, v["version"], f"files/{v['entry']}"),
                }
                for v in versions
            ],
        }

    def _view(self, row: store.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "title": row["title"],
            "kind": row["kind"],
            "name": row["name"],
            "size": row["size"],
            "version": row["version"],
            "made_by": row["made_by"],
            "opener": self._opener(row["name"]),
            "created_at": row["created_at"].isoformat(),
            "updated_at": row["updated_at"].isoformat(),
        }

    def _opener(self, name: str) -> str | None:
        suffix = Path(name).suffix.lower().lstrip(".")
        for opener in self.plugins.openers():
            if suffix and suffix in {str(e).lower().lstrip(".") for e in opener["extensions"]}:
                return str(opener["id"])
        return None

    async def count_changes(self, session_id: str) -> None:
        """Count again what the branches of a conversation's Workers changed:
        its Bot may have gone on in one by itself, which no Worker reports."""
        for branch_id in await self._branches(session_id):
            try:
                await self.projects.sync_branch_facts(branch_id)
            except (ProjectError, MachineError, MachineOffline) as exc:
                log.info("outputs: changes on %s not counted: %s", branch_id, exc)

    async def _changes(self, session_id: str) -> list[dict[str, Any]]:
        views = [await self._change_view(s) for s in (await self._branches(session_id)).values()]
        return [view for view in views if view is not None]

    async def _branches(self, session_id: str) -> dict[str, dict[str, Any]]:
        """The branches worked on, each with the latest Worker session on it."""
        sessions = await self.workers.list_sessions(conversation_id=session_id)
        if not sessions:
            try:
                sessions = [await self.workers.get_session(session_id)]
            except KeyError:
                return {}
        found: dict[str, dict[str, Any]] = {}
        for session in sessions:
            if branch_id := str(session.get("branch_id") or ""):
                found.setdefault(branch_id, session)
        return found

    async def _change_view(self, session: Mapping[str, Any]) -> dict[str, Any] | None:
        try:
            branch = await self.projects.get_branch(str(session["branch_id"]))
        except ProjectError:
            return None
        if not branch["changes"]:
            return None
        return {
            "id": f"{CHANGES}{session['id']}",
            "session_id": session["conversation_id"] or session["id"],
            "title": "代码变更",
            "kind": "changes",
            "name": branch["name"],
            "size": 0,
            "version": 0,
            "made_by": {"kind": "worker", "id": session["worker"]},
            "opener": None,
            "created_at": session["started_at"],
            "updated_at": session["last_activity_at"],
            "changes": {
                "worker_session_id": session["id"],
                "project_id": session["project_id"],
                "branch": branch["name"],
                "added": branch["changes"]["added_count"],
                "removed": branch["changes"]["removed_count"],
            },
        }

    async def _change(self, output_id: str) -> dict[str, Any]:
        session = await self.workers.get_session(output_id.removeprefix(CHANGES))
        view = await self._change_view(session) if session["branch_id"] else None
        if view is None:
            raise KeyError(f"no output {output_id!r}")
        return {**view, "versions": []}

    async def open_with_plugin(self, output_id: str, version: int | None = None) -> dict[str, Any]:
        """What the plugin that opens this kind of file makes of a version:
        ``{shape, files_url}``, the shape's own files below ``files_url``.
        Raises ``KeyError`` when no active plugin opens it."""
        row = await self._row(output_id, version)
        opener = self._opener(row["name"])
        if opener is None:
            raise KeyError(f"a plugin that opens {row['name']}")
        work = self.files.folder(output_id, row["version"], "work") / opener
        work.mkdir(parents=True, exist_ok=True)
        path = self.files.folder(output_id, row["version"]) / row["entry"]
        shape = await self.plugins.open_file(
            opener, prakta_sdk.OpenedFile(path=str(path), name=row["name"], work_dir=str(work))
        )
        signed = self.files.signed(output_id, row["version"], f"work/{opener}/")
        return {"shape": shape, "files_url": FILES + signed}

    async def download(self, output_id: str, version: int | None = None) -> tuple[Path, str]:
        """A version as one file, a page with its files as a zip; and the name
        to save it under."""
        row = await self._row(output_id, version)
        if row["entry"] == row["name"]:
            return self.files.folder(output_id, row["version"]) / row["name"], row["name"]
        path = await asyncio.to_thread(self.files.archive, output_id, row["version"])
        return path, f"{row['name']}.zip"

    def serve(self, token: str, output_id: str, version: str, path: str) -> Served | None:
        return self.files.serve(token, output_id, version, path)

    async def _row(self, output_id: str, version: int | None) -> store.Row:
        async with self.db.connection() as conn:
            made = await store.versions(conn, output_id)
        row = next((v for v in made if version is None or v["version"] == version), None)
        if row is None:
            raise KeyError(f"no output {output_id!r} with version {version or 1}")
        return row

    # -- the owner's changes -------------------------------------------------

    async def comment(
        self,
        output_id: str,
        places: Sequence[Mapping[str, str]],
        *,
        version: int | None = None,
        more: str = "",
    ) -> dict[str, Any]:
        """Send comments, each ``{place, text, path?}``, as one message to
        whoever made the output."""
        if not any(p["text"].strip() for p in places) and not more.strip():
            raise ValueError("say what to change")
        output = await self.get(output_id)
        session_id = str(output["session_id"])
        place = await self._place(session_id)
        bot = place is not None
        if output["kind"] == "changes":
            made = output["changes"]
            about = messages.about_change_comments(
                made["worker_session_id"],
                made["project_id"],
                made["branch"],
                has_tool=place != "setup",
            )
            text = messages.comments(output["title"], None, places, more)
        else:
            on = version or output["version"]
            await self._row(output_id, on)
            about = messages.about_comments(
                output_id, on, output["name"], places, bot=bot, has_tool=place == "task"
            )
            text = messages.comments(output["title"], on, places, more)
        if bot:
            await self.routing.note(session_id, about)
            await self.routing.owner_message(text, conversation_id=session_id)
        else:
            own = output["kind"] == "changes"
            await self.workers.send(session_id, text if own else f"{text}\n\n({about})")
        return output

    async def correct(self, output_id: str, text: str, *, base: int) -> dict[str, Any]:
        """The owner's own wording as the next version of a text; raises
        :class:`OutputConflict` when ``base`` is not the latest."""
        row = await self._row(output_id, None)
        if row["kind"] != "text":
            raise ValueError("only a text can be corrected in place")

        async def chunks() -> AsyncIterator[bytes]:
            yield text.encode("utf-8")

        async with self._lock(output_id):
            version = await self._next(output_id)
            if version != base + 1:
                raise OutputConflict(f"version {version - 1} was made meanwhile")
            stored = await self.files.receive(
                output_id, version, row["name"], chunks(), folder=False
            )
            async with self.db.transaction() as conn:
                await store.insert_version(conn, _version(output_id, version, stored, OWNER))
        view = await self._changed(output_id)
        await self._tell(view, messages.corrected(view["title"], output_id, version))
        return view

    async def restore(self, output_id: str, version: int) -> dict[str, Any]:
        """Make an older version the latest one again."""
        async with self._lock(output_id):
            old = await self._row(output_id, version)
            new = await self._next(output_id)
            if new == version + 1:
                raise ValueError(f"version {version} is the latest one")
            await asyncio.to_thread(self.files.copy, output_id, version, new)
            async with self.db.transaction() as conn:
                await store.insert_version(
                    conn,
                    {
                        **old,
                        "version": new,
                        "made_by": OWNER,
                        "made_in": "",
                        "from_version": version,
                    },
                )
        view = await self._changed(output_id)
        await self._tell(view, messages.restored(view["title"], output_id, version, new))
        return view

    async def rename(self, output_id: str, title: str) -> dict[str, Any]:
        await self._row(output_id, None)
        if not title.strip():
            raise ValueError("an output needs a title")
        async with self.db.transaction() as conn:
            await store.set_title(conn, output_id, title.strip())
        return await self._changed(output_id)

    async def remove(self, output_id: str) -> None:
        view = await self.get(output_id)
        if view["kind"] == "changes":
            raise ValueError("code changes go away with their branch")
        async with self._lock(output_id):
            async with self.db.transaction() as conn:
                await store.delete(conn, output_id)
            await asyncio.to_thread(self.files.remove, output_id)
        gone = {"id": output_id, "session_id": view["session_id"]}
        await self._publish("remove", gone)
        await self._notify(view["session_id"])

    async def _tell(self, view: Mapping[str, Any], text: str) -> None:
        """Let the Bot know with its next message; nobody is woken for it."""
        if await self._place(view["session_id"]) is not None:
            await self.routing.note(view["session_id"], text)

    async def _place(self, session_id: str) -> str | None:
        """The kind of conversation; ``None`` for a Worker's session."""
        try:
            return str((await self.routing.conversation(session_id))["place_kind"])
        except KeyError:
            return None

    # -- telling others --------------------------------------------------------

    def _lock(self, output_id: str) -> asyncio.Lock:
        # Weakly held, as routing's: a lock lives while someone uses it.
        lock = self._locks.get(output_id)
        if lock is None:
            lock = self._locks[output_id] = asyncio.Lock()
        return lock

    async def _changed(self, output_id: str) -> dict[str, Any]:
        async with self.db.connection() as conn:
            row = await store.get(conn, output_id)
        if row is None:
            raise KeyError(f"no output {output_id!r}")
        view = self._view(row)
        await self._publish("upsert", view)
        await self._notify(view["session_id"])
        return view

    async def _publish(self, op: str, data: dict[str, Any]) -> None:
        if self.live is not None:
            await self.live.publish_now(TOPIC, op, data)

    async def _notify(self, session_id: str) -> None:
        for listener in list(self._listeners):
            try:
                await listener(session_id)
            except Exception:
                log.exception("outputs: a listener failed for %s", session_id)


def _version(
    output_id: str, version: int, stored: Stored, made_by: Mapping[str, str], made_in: str = ""
) -> store.Row:
    return {
        "output_id": output_id,
        "version": version,
        "kind": stored.kind,
        "name": stored.name,
        "entry": stored.entry,
        "size": stored.size,
        "made_by": dict(made_by),
        "made_in": made_in,
        "from_version": None,
    }


def _title(stored: Stored) -> str:
    """The file name, without an extension everybody knows."""
    path = Path(stored.name)
    known = path.suffix.lower() in (*MARKDOWN, ".html", ".htm") or mimetypes.guess_type(path)[0]
    return path.stem if known else stored.name
