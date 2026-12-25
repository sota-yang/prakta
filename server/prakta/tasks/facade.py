"""The ``tasks`` block: what the owner asked for and follows."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from prakta import Facade
from prakta.db import Database
from prakta.live import Live
from prakta.outputs import Outputs
from prakta.projects import Projects
from prakta.routing import (
    QUOTED_EVENT,
    Cause,
    Routing,
    task_brief,
    task_done,
    task_done_note,
    task_project,
    without_places,
)
from prakta.sessions import Sessions
from prakta.things import Things
from prakta.workers import Workers

from . import store

log = logging.getLogger("prakta.tasks")

STATES = ("waiting", "running", "done")
#: Live topic: ``snapshot`` is what the owner is following, ``upsert`` one
#: task that changed.
TOPIC = "tasks"
TITLE_CHARS = 40
#: How much of a result goes into a list row, and into another conversation.
RESULT_LINE = 200
RESULT_REPORT = 6000


def cut_title(text: str, limit: int = TITLE_CHARS) -> str:
    """A title from the request's first non-empty line."""
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


class Tasks(Facade):
    """One conversation per piece of work.

    Invariants:

    * A task's id is its conversation's, and so are its title and Bot. Its
      state and result are what the things block derives for it: an open ask
      -> ``waiting``; the Bot or a Worker busy -> ``running``; else ``done``.
    * A task asked for in another conversation reports there once, when it is
      done for the first time. In the owner's own chat in the shell nobody
      is woken for it: the shell already shows the result.
    * The title is the conversation's; without one given, the request's first
      line stands in until the default model named it.
    """

    dependencies = (Database, Live, Routing, Things, Sessions, Outputs, Projects, Workers)

    def __init__(
        self,
        db: Database,
        live: Live | None,
        routing: Routing,
        things: Things,
        sessions: Sessions,
        outputs: Outputs,
        projects: Projects,
        workers: Workers,
    ) -> None:
        self.db = db
        self.live = live
        self.routing = routing
        self.things = things
        self.sessions = sessions
        self.outputs = outputs
        self.projects = projects
        self.workers = workers
        self._background: set[asyncio.Task[None]] = set()
        self._reporting = asyncio.Lock()
        #: Tasks between two Bots: the first one has stopped, but not at an end.
        self._changing_hands: set[str] = set()
        things.add_view_listener(self._on_thing)
        outputs.add_listener(self._on_outputs)
        if live is not None:
            live.register_snapshot(TOPIC, self._snapshot)

    async def start(self) -> None:
        """Catch up on what happened to tasks, and make the reports still
        owed, since the server stopped."""
        async with self.db.transaction() as conn:
            unfinished = await store.unfinished(conn)
        for task_id in unfinished:
            with contextlib.suppress(KeyError):
                await self._on_thing(await self.things.get(task_id))
        async with self.db.transaction() as conn:
            owing = await store.owing(conn)
        for task_id in owing:
            await self._report(task_id)

    async def stop(self) -> None:
        background, self._background = self._background, set()
        for job in background:
            job.cancel()
        await asyncio.gather(*background, return_exceptions=True)

    # -- opening -------------------------------------------------------------

    async def open(
        self,
        text: str,
        *,
        agent_id: str | None = None,
        title: str = "",
        project_id: str = "",
        asked_in: str = "",
        rule_id: str = "",
        model: str = "",
        effort: str = "",
    ) -> dict[str, Any]:
        """Open a task on ``text`` and set its Bot to work.

        ``asked_in`` is the conversation a Bot opens it from (``agent_id``
        then defaults to that Bot); ``rule_id`` the rule that fired. Without
        either the owner opened it. Raises :class:`KeyError` for an unknown
        conversation or Bot and :class:`~prakta.projects.ProjectError` for an
        unknown project."""
        if not text.strip():
            raise ValueError("say what the task is about")
        place = await self._place_of_work(project_id) if project_id else ""
        asked: dict[str, Any] = {}
        source: dict[str, Any] = {}
        if asked_in:
            source = await self.routing.conversation(asked_in)
            asked_in = str(source["id"])
            asked = await self.routing.asked_from(asked_in)
        bot = agent_id or str(source.get("agent_id") or "") or self.routing.fallback_agent
        # What happened names a rule's task, however long it is.
        named = cut_title(title) if rule_id else title.strip()
        first = named or cut_title(without_places(text))
        conv = await self.routing.open_task(bot, first, model=model, effort=effort)
        task_id = str(conv["id"])
        async with self.db.transaction() as conn:
            await store.insert(
                conn,
                {
                    "id": task_id,
                    "title": first,
                    "goal": text.strip(),
                    "agent_id": bot,
                    "project_id": project_id,
                    "asked_in": asked_in,
                    "asked_from": asked,
                    "rule_id": rule_id,
                },
            )
        if place:
            await self.routing.note(task_id, place)
        if asked_in:
            await self.things.record_start(
                task_id,
                {"kind": "conversation_turn", "session_id": asked_in, "text": first},
                kind="conversation",
            )
            await self.routing.deliver(
                task_id,
                task_brief(text, opened_in=_place(source)),
                Cause("task", ref=asked_in, metadata={"what": "opened", "text": text.strip()}),
                speaker={"kind": "agent", "id": str(source["agent_id"])},
            )
        elif rule_id:
            cause = Cause("schedule", ref=rule_id)
            await self.routing.deliver(task_id, text, cause, note=QUOTED_EVENT)
        else:
            await self.routing.owner_message(text, conversation_id=task_id)
        if not named:
            self._later(self._name(task_id, first, without_places(text)))
        return await self.get(task_id)

    async def _place_of_work(self, project_id: str) -> str:
        project = await self.projects.get_project(project_id)
        return task_project(
            project_id=project_id,
            path=str(project.get("path") or ""),
            notes=await self.projects.notes(project_id),
        )

    async def open_approved(self, spec: Mapping[str, Any]) -> str:
        """Open a task the owner agreed to; returns what to tell the
        conversation that asked for it."""
        task = await self.open(
            str(spec["prompt"]),
            title=str(spec.get("title") or ""),
            asked_in=str(spec["asked_in"]),
        )
        return (
            f'Your owner agreed. The task "{task["title"]}" ({task["id"]}) is under way; its '
            "result comes back here by itself."
        )

    async def _name(self, task_id: str, cut: str, text: str) -> None:
        name = await self.things.short_name(text)
        if not name:
            return
        async with self.db.transaction() as conn:
            renamed = await store.rename_from(conn, task_id, cut, name)
        if renamed:
            await self.routing.rename(task_id, name)
            await self._publish(task_id)

    # -- reading -------------------------------------------------------------

    async def get(self, task_id: str) -> dict[str, Any]:
        """The ``Task`` view with its whole result; raises ``KeyError``."""
        async with self.db.transaction() as conn:
            row = await store.get(conn, task_id)
        if row is None:
            raise KeyError(f"no task {task_id!r}")
        [view] = await self._views([row])
        return {**view, "result": row["result"].strip() or None}

    async def list_tasks(
        self,
        *,
        states: Sequence[str] = (),
        following: bool = False,
        archived: bool = False,
        agent_id: str = "",
        project_id: str = "",
        query: str = "",
        cursor: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        """``{items, next_cursor}``, the latest set to work first, so that
        finishing one or looking at it moves nothing. ``following`` keeps what
        is under way, pinned or was finished within the last seven days."""
        before = None
        if cursor:
            at, _, last_id = cursor.partition("|")
            before = (datetime.fromisoformat(at), last_id)
        async with self.db.transaction() as conn:
            rows = await store.find(
                conn,
                states=states,
                following=following,
                archived=archived,
                agent_id=agent_id,
                project_id=project_id,
                query=query,
                before=before,
                limit=limit + 1,
            )
        page = rows[:limit]
        last = page[-1] if len(rows) > limit else None
        return {
            "items": await self._views(page),
            "next_cursor": f"{last['started_at'].isoformat()}|{last['id']}" if last else None,
        }

    async def _views(self, rows: Sequence[store.Row]) -> list[dict[str, Any]]:
        ids = [str(row["id"]) for row in rows]
        workers = await self.sessions.workers_of(ids)
        outputs = await self.outputs.of_sessions(ids)
        return [
            {
                "id": row["id"],
                "title": row["title"],
                "goal": without_places(row["goal"]),
                "bot_id": row["agent_id"],
                "state": row["state"],
                "seen": row["seen"],
                "pinned": row["pinned"],
                "archived": row["archived_at"] is not None,
                "project_id": row["project_id"] or None,
                "asked_in": row["asked_in"] or None,
                "rule_id": row["rule_id"] or None,
                "result": _clip(row["result"], RESULT_LINE) or None,
                "workers": workers.get(row["id"], []),
                "outputs": [
                    {key: made[key] for key in ("id", "title", "kind", "name", "version")}
                    for made in outputs.get(row["id"], [])
                ],
                "created_at": row["created_at"].isoformat(),
                "updated_at": row["changed_at"].isoformat(),
                "started_at": row["started_at"].isoformat(),
                "done_at": row["done_at"].isoformat() if row["done_at"] else None,
            }
            for row in rows
        ]

    # -- the owner's changes ---------------------------------------------------

    async def update(
        self,
        task_id: str,
        *,
        title: str | None = None,
        pinned: bool | None = None,
        archived: bool | None = None,
        seen: bool | None = None,
    ) -> dict[str, Any]:
        await self.get(task_id)
        now = datetime.now(UTC)
        changes: dict[str, Any] = {}
        if pinned is not None:
            changes["pinned"] = pinned
        if archived is not None:
            changes["archived_at"] = now if archived else None
        if seen is not None:
            changes["seen_at"] = now if seen else None
        if title is not None:
            changes["title"] = title.strip()
            if not changes["title"]:
                raise ValueError("a task needs a title")
            await self.routing.rename(task_id, changes["title"])
        if changes:
            async with self.db.transaction() as conn:
                await store.update(conn, task_id, **changes)
        return await self._publish(task_id)

    async def hand_over(self, task_id: str, agent_id: str) -> dict[str, Any]:
        """Give the task to another Bot, which goes on with its history."""
        await self.get(task_id)
        self._changing_hands.add(task_id)
        try:
            await self.routing.hand_over(task_id, agent_id)
        finally:
            self._changing_hands.discard(task_id)
        async with self.db.transaction() as conn:
            await store.update(conn, task_id, agent_id=agent_id)
        return await self._publish(task_id)

    async def stop_work(self, task_id: str) -> dict[str, str] | None:
        """Stop the task's Bot, then its Workers; a message to it goes on with
        it. What was at work, by id (the Bot by the task's), and why it goes
        on; empty when it stopped. ``None`` when nothing was under way. An open
        question to the owner stays open."""
        task = await self.get(task_id)
        turn, why = True, ""
        try:
            turn = await self.routing.stop_turn(task_id)
        except TimeoutError:
            why = "its turn did not end in time"
        # After the Bot, which may start another while it is at work.
        workers = await self.workers.stop_all(task_id)
        if not turn and not workers and task["state"] != "waiting":
            return None
        return {task_id: why, **workers}

    async def give_up_agent(self, agent_id: str) -> None:
        """An agent is about to be deleted: the main one goes on with the
        tasks it has not finished."""
        async with self.db.transaction() as conn:
            unfinished = await store.unfinished(conn, agent_id=agent_id)
        for task_id in unfinished:
            await self.hand_over(task_id, self.routing.fallback_agent)

    # -- following ---------------------------------------------------------------

    async def _on_thing(self, view: dict[str, Any]) -> None:
        if view["id"] != view["root_session_id"]:
            return
        task_id, done = str(view["id"]), view["status"] == "done"
        if done and task_id in self._changing_hands:
            return
        async with self.db.transaction() as conn:
            changed = await store.set_state(
                conn,
                task_id,
                state=view["status"],
                result=view["result"] or "",
                done_at=datetime.fromisoformat(view["ended_at"]) if done else None,
            )
        if changed:
            await self._publish(task_id)
            if done:
                self._later(self.outputs.count_changes(task_id))
        if done:
            self._later(self._report(task_id))

    async def _on_outputs(self, session_id: str) -> None:
        with contextlib.suppress(KeyError):
            await self._publish(session_id)

    async def _report(self, task_id: str) -> None:
        """Tell the conversation a task was asked for in what came of it,
        once. Marked only when told: a server that stops in between tells at
        its next start."""
        async with self._reporting:
            async with self.db.transaction() as conn:
                row = await store.get(conn, task_id)
            if row is None or row["state"] != "done" or not row["asked_in"] or row["reported_at"]:
                return
            try:
                await self._tell(row)
            except Exception:
                log.exception("tasks: reporting %s to %s failed", task_id, row["asked_in"])

    async def _tell(self, row: store.Row) -> None:
        task_id = str(row["id"])
        asked: dict[str, Any] = row["asked_from"] or {}
        told = {
            "title": row["title"],
            "task_id": task_id,
            "result": _clip(row["result"], RESULT_REPORT),
        }
        source = await self.routing.conversation(row["asked_in"])
        if source["place_kind"] == "owner_dm" and not asked.get("reply_target"):
            async with self.db.transaction() as conn:
                await self.routing.note(source["id"], task_done_note(**told), conn=conn)
                await store.update(conn, task_id, reported_at=datetime.now(UTC))
            return
        if not await self.routing.delivered_cause_refs(
            "task", [task_id], conversation_id=str(source["id"])
        ):
            await self.routing.deliver(
                source["id"],
                task_done(**told),
                Cause("task", ref=task_id, metadata={"what": "done", "text": row["title"]}),
                answer=asked,
                # Where an answer is due outside, telling twice is better than
                # a turn that does not know where it belongs.
                once="" if asked.get("reply_target") else f"task-done:{task_id}",
            )
        async with self.db.transaction() as conn:
            await store.update(conn, task_id, reported_at=datetime.now(UTC))

    async def _snapshot(self, _topic: str) -> dict[str, Any]:
        return {"items": (await self.list_tasks(following=True, limit=200))["items"]}

    async def _publish(self, task_id: str) -> dict[str, Any]:
        view = await self.get(task_id)
        if self.live is not None:
            row = {**view, "result": _clip(view["result"] or "", RESULT_LINE) or None}
            await self.live.publish_now(TOPIC, "upsert", row)
        return view

    def _later(self, job: Any) -> None:
        async def run() -> None:
            try:
                await job
            except Exception:
                log.exception("tasks: a background step failed")

        task = asyncio.get_running_loop().create_task(run())
        self._background.add(task)
        task.add_done_callback(self._background.discard)


def _place(conversation: Mapping[str, Any]) -> str:
    kind = conversation["place_kind"]
    if kind == "owner_dm":
        return "your chat with your owner"
    if kind == "chat":
        return f'the chat "{conversation["place"]["title"] or conversation["chat_id"]}"'
    if kind == "agent":
        return f"your conversation with the Bot {conversation['peer_agent_id']}"
    return f"the conversation {conversation['id']}"
