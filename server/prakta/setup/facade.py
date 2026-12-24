# ruff: noqa: RUF001
"""The ``setup`` block: the main Bot sets up a Bot, a plugin or a skill.

Each thing has one conversation, beside its page. What a turn there changed is
found by comparing the thing before and after, so the Bot has nothing to report
and the way it made a change does not matter.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from typing import Any

from prakta import Facade
from prakta.agents import Agents
from prakta.db import Database
from prakta.live import Live
from prakta.noeta_host import TurnEnd
from prakta.plugins import Plugins
from prakta.routing import Routing
from prakta.schedules import Schedules
from prakta.things import Things

from . import store
from .subjects import BotSubject, PluginSubject, SkillSubject, State, Subject

log = logging.getLogger("prakta.setup")

KINDS = ("bot", "plugin", "skill")
#: Live topic: ``{kind, subject_id}`` of what has a new or undone change.
TOPIC = "setup"


class ChangedSince(Exception):
    """A change cannot be undone: what it changed was changed again."""


class Setup(Facade):
    """Invariants:

    * How a thing is gets kept when a turn about it begins and compared when
      it ends; what the owner changed by hand in between counts as the turn's.
    * Undoing writes back what was there before, all of it or nothing: nothing
      when any part is no longer as the change left it.
    * The Bot is told how the thing is with the first message, and again only
      when that is different from what it was last told.
    """

    dependencies = (Database, Live, Agents, Plugins, Things, Routing, Schedules)

    def __init__(
        self,
        db: Database,
        live: Live | None,
        agents: Agents,
        plugins: Plugins,
        things: Things,
        routing: Routing,
        schedules: Schedules,
    ) -> None:
        self.db = db
        self.live = live
        self.routing = routing
        self.plugins = plugins
        self._subjects: dict[str, Subject] = {
            "bot": BotSubject(agents, plugins, schedules, routing),
            "plugin": PluginSubject(agents, plugins),
            "skill": SkillSubject(agents, plugins),
        }
        self._lock = asyncio.Lock()
        #: Conversations :meth:`send` has begun a turn in already.
        self._sending: set[str] = set()
        things.add_listener(self._on_message)

    def _subject(self, kind: str) -> Subject:
        if kind not in self._subjects:
            raise KeyError(f"nothing of the kind {kind!r} can be set up")
        return self._subjects[kind]

    async def _state(self, kind: str, subject_id: str) -> State:
        try:
            state = await self._subject(kind).state(subject_id)
        except KeyError:
            return {}
        # As it comes back from the table, so that two of them compare.
        return json.loads(json.dumps(state, default=str))

    # -- the conversation ----------------------------------------------------

    async def get(self, kind: str, subject_id: str) -> dict[str, Any]:
        """``Setup``: its conversation, if it has one, and what came of it.
        Raises :class:`KeyError` when there is no such thing."""
        await self._subject(kind).name(subject_id)
        async with self.db.transaction() as conn:
            thread = await store.thread(conn, kind, subject_id)
            changes = await store.changes(conn, thread["conversation_id"]) if thread else []
        return {
            "session_id": thread["conversation_id"] if thread else None,
            "changes": [_view(row) for row in changes],
        }

    async def send(self, kind: str, subject_id: str, text: str = "") -> dict[str, Any]:
        """The owner says what to set up; without ``text`` the Bot looks for
        itself. Raises :class:`KeyError` when there is no such thing."""
        subject = self._subject(kind)
        name = await subject.name(subject_id)
        conversation = await self.routing.setup_conversation(f"{kind}:{subject_id}", name)
        conversation_id = str(conversation["id"])
        async with self.db.transaction() as conn:
            await store.add_thread(conn, kind, subject_id, conversation_id)
        about = await subject.about(subject_id)
        told = hashlib.sha256(about.encode()).hexdigest()
        thread = await self._thread(conversation_id)
        assert thread is not None
        note = "" if thread["told"] == told else about
        if not text.strip():
            text = f"配置「{name}」"
            if kind == "plugin":
                note = f"{note}\n\n{await self._checked(subject_id)}".strip()
        await self._begin(conversation_id)
        self._sending.add(conversation_id)
        try:
            await self.routing.owner_message(text, conversation_id=conversation_id, note=note)
        except BaseException:
            await self._set(conversation_id, running=False)
            raise
        finally:
            self._sending.discard(conversation_id)
        await self._set(conversation_id, told=told)
        return await self.get(kind, subject_id)

    async def _checked(self, plugin: str) -> str:
        check = await self.plugins.check(plugin)
        return (
            f"Checked just now: {'it works' if check['ok'] else 'it does not work yet'}. "
            + (check["text"])
        )

    async def _thread(self, conversation_id: str) -> store.Row | None:
        async with self.db.transaction() as conn:
            return await store.thread_of(conn, conversation_id)

    async def _set(self, conversation_id: str, **values: Any) -> None:
        async with self.db.transaction() as conn:
            await store.set_thread(conn, conversation_id, **values)

    # -- what a turn changed ---------------------------------------------------

    async def _on_message(self, session_id: str, kind: str) -> None:
        # An answer or a Worker's report wakes the Bot as the owner does.
        about = kind == "conversation" and session_id.startswith("setup-")
        if about and session_id not in self._sending:
            await self._begin(session_id)

    async def _begin(self, conversation_id: str) -> None:
        async with self._lock:
            thread = await self._thread(conversation_id)
            if thread is None or thread["running"]:
                return
            state = await self._state(thread["kind"], thread["subject_id"])
            await self._set(conversation_id, state=state, running=True)

    async def on_turn_end(self, turn: TurnEnd) -> None:
        """The noeta host's end-of-turn hook, after the one that commits what
        the Bot wrote."""
        if turn.task_id != turn.root_id or not turn.root_id.startswith("setup-"):
            return
        conversation_id = str((await self.routing.conversation(turn.root_id))["id"])
        async with self._lock:
            thread = await self._thread(conversation_id)
            if thread is None or not thread["running"]:
                return
            kind, subject_id = thread["kind"], thread["subject_id"]
            now = await self._state(kind, subject_id)
            fields = _difference(thread["state"], now)
            async with self.db.transaction() as conn:
                # The next message may be waiting already: it starts from here.
                await store.set_thread(conn, conversation_id, state=now, running=False)
                if fields:
                    change = {
                        "id": f"change-{uuid.uuid4().hex[:12]}",
                        "conversation_id": conversation_id,
                        "fields": fields,
                    }
                    await store.add_change(conn, change)
        if fields:
            await self._publish(kind, subject_id)

    async def undo(self, change_id: str) -> dict[str, Any]:
        """Put back what one change replaced. Raises :class:`KeyError` for an
        unknown one and :class:`ChangedSince`."""
        async with self._lock:
            async with self.db.transaction() as conn:
                change = await store.change(conn, change_id)
            if change is None:
                raise KeyError(f"no change {change_id!r}")
            if change["undone_at"] is not None:
                return _view(change)
            kind, subject_id = change["kind"], change["subject_id"]
            state = await self._state(kind, subject_id)
            again = [
                field["title"]
                for field in change["fields"]
                if _value(state, field["key"]) != field["now"]
            ]
            if again:
                raise ChangedSince(f"之后又改过：{'、'.join(again)}")
            subject = self._subject(kind)
            for field in change["fields"]:
                await subject.put(subject_id, field["key"], field["was"])
            after = await self._state(kind, subject_id)
            async with self.db.transaction() as conn:
                await store.mark_undone(conn, change_id)
                # Undoing in the middle of a turn is not what the turn changed.
                await store.set_thread(conn, change["conversation_id"], state=after)
                change = await store.change(conn, change_id)
        assert change is not None
        await self._publish(kind, subject_id)
        return _view(change)

    async def _publish(self, kind: str, subject_id: str) -> None:
        if self.live is not None:
            data = {"kind": kind, "subject_id": subject_id}
            await self.live.publish_now(TOPIC, "upsert", data)


def _value(state: State, key: str) -> Any:
    return state[key]["value"] if key in state else None


def _difference(before: State, after: State) -> list[dict[str, Any]]:
    out = []
    # In the order of ``after``: a state read back from its table has lost its own.
    for key in {**after, **before}:
        was, now = _value(before, key), _value(after, key)
        if was == now:
            continue
        known = after.get(key) or before[key]
        out.append(
            {
                "key": key,
                "title": known["title"],
                "before": before[key]["shown"] if key in before else known["absent"],
                "after": after[key]["shown"] if key in after else known["absent"],
                "long": known["long"],
                "was": was,
                "now": now,
            }
        )
    return out


def _view(row: store.Row) -> dict[str, Any]:
    """``SetupChange``."""
    shown = ("key", "title", "before", "after", "long")
    return {
        "id": row["id"],
        "session_id": row["conversation_id"],
        "at": row["at"].isoformat(),
        "undone": row["undone_at"] is not None,
        "fields": [{k: field[k] for k in shown} for field in row["fields"]],
    }
