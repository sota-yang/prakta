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
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from prakta import Facade
from prakta.agents import Agents
from prakta.asks import Asks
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
#: Where else a part of one thing shows, by the first word of its key: what is
#: denied to a Bot on its page is denied to it on the plugin's page too.
ELSEWHERE = {
    "plugin": ("bot",),
    "skill": ("bot",),
    "bot": ("plugin", "skill"),
    "action": ("action",),
    "file": ("file",),
    "automation": ("automation",),
    "chat": ("chat",),
}


class CannotUndo(Exception):
    """A change stays. ``code`` says why: ``changed_since``, ``refused`` (a
    part does not go back now) or ``not_kept`` (there is no copy of what was
    there before, so it never will)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Setup(Facade):
    """Invariants:

    * How a thing is gets kept when a turn about it begins and compared when
      it ends; what the owner changed by hand in between counts as the turn's,
      what they undid does not.
    * Undoing writes back what was there before: nothing when any part is no
      longer as the change left it or refuses to go back. The one thing there
      is no copy of is a secret; its field then says ``not_restored``.
    * The Bot is told how the thing is with the first message, and again only
      when that is different from what it was last told.
    """

    dependencies = (Database, Live, Agents, Plugins, Things, Routing, Schedules, Asks)

    def __init__(
        self,
        db: Database,
        live: Live | None,
        agents: Agents,
        plugins: Plugins,
        things: Things,
        routing: Routing,
        schedules: Schedules,
        asks: Asks,
    ) -> None:
        self.db = db
        self.live = live
        self.routing = routing
        self.plugins = plugins
        self.asks = asks
        self._subjects: dict[str, Subject] = {
            "bot": BotSubject(agents, plugins, schedules, routing),
            "plugin": PluginSubject(agents, plugins),
            "skill": SkillSubject(agents, plugins),
        }
        self._lock = asyncio.Lock()
        #: Conversations :meth:`send` has begun a turn in already.
        self._sending: set[str] = set()
        #: By conversation: what is sent there goes in one after the other.
        self._line: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        things.add_listener(self._on_message)

    def _subject(self, kind: str) -> Subject:
        if kind not in self._subjects:
            raise KeyError(f"nothing of the kind {kind!r} can be set up")
        return self._subjects[kind]

    async def _state(self, kind: str, subject_id: str) -> State:
        subject = self._subject(kind)
        try:
            await subject.name(subject_id)
        except KeyError:
            return {}
        # Past this it is there: whatever fails is no sign that it is gone.
        state = await subject.state(subject_id)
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
        itself, unless it is at it already or waits for an answer. Raises
        :class:`KeyError` when there is no such thing."""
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
        if not (said := bool(text.strip())):
            text = f"配置「{name}」"
            if kind == "plugin":
                note = f"{note}\n\n{await self._checked(subject_id)}".strip()
        async with self._line[conversation_id]:
            joins = await self.routing.in_turn(conversation_id)
            if not said and (joins or await self.asks.list_open(session_id=conversation_id)):
                return await self.get(kind, subject_id)
            began = await self._begin(conversation_id, joins=joins)
            self._sending.add(conversation_id)
            try:
                await self.routing.owner_message(text, conversation_id=conversation_id, note=note)
            except BaseException:
                if began and not joins:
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
            await self._begin(session_id, joins=await self.routing.joined_turn(session_id))

    async def _begin(self, conversation_id: str, *, joins: bool) -> bool:
        """Whether it was not known yet that a turn is under way. A message
        that ``joins`` one leaves what was kept when that turn began."""
        async with self._lock:
            thread = await self._thread(conversation_id)
            if thread is None or thread["running"]:
                return False
            kept: dict[str, Any] = {}
            if not joins:
                kept["state"] = await self._state(thread["kind"], thread["subject_id"])
            await self._set(conversation_id, running=True, **kept)
            return True

    async def on_turn_end(self, turn: TurnEnd) -> None:
        """The noeta host's end-of-turn hook, after the one that commits what
        the Bot wrote."""
        if turn.task_id != turn.root_id or not turn.root_id.startswith("setup-"):
            return
        conversation_id = str((await self.routing.conversation(turn.root_id))["id"])
        async with self._lock:
            thread = await self._thread(conversation_id)
            if thread is None:
                return
            # Not running: a message that waited for the last turn to end began
            # this one, and what that turn left is kept.
            kind, subject_id = thread["kind"], thread["subject_id"]
            now = await self._state(kind, subject_id)
            fields = _difference(thread["state"], now)
            async with self.db.transaction() as conn:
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
        unknown one and :class:`CannotUndo`."""
        async with self._lock:
            async with self.db.transaction() as conn:
                change = await store.change(conn, change_id)
                threads = await store.threads(conn)
            if change is None:
                raise KeyError(f"no change {change_id!r}")
            if change["undone_at"] is not None:
                return _view(change)
            kind, subject_id, fields = change["kind"], change["subject_id"], change["fields"]
            state = await self._state(kind, subject_id)
            again = [f["title"] for f in fields if _value(state, f["key"]) != f["now"]]
            if again:
                raise CannotUndo("changed_since", f"之后又改过：{'、'.join(again)}")
            # What is undone while a turn is under way is not what it changed.
            under_way = [
                (thread, await self._state(thread["kind"], thread["subject_id"]))
                for thread in threads
                if thread["running"] or await self.routing.in_turn(thread["conversation_id"])
            ]
            await self._put_back(kind, subject_id, fields)
            state = await self._state(kind, subject_id)
            for field in fields:
                if _value(state, field["key"]) != field["was"]:
                    field["not_restored"] = True
            if all(field.get("not_restored") for field in fields):
                titles = "、".join(field["title"] for field in fields)
                raise CannotUndo("not_kept", f"无法恢复：{titles}。修改前的内容没有保存")
            undone = {field["key"] for field in fields}
            touched = {name for key in undone for name in ELSEWHERE.get(_first(key), ())}
            for thread, before in under_way:
                same = (thread["kind"], thread["subject_id"]) == (kind, subject_id)
                after = await self._state(thread["kind"], thread["subject_id"])
                # What else the turn changed while this was undone stays its own.
                keys = [
                    key
                    for key in {**before, **after}
                    if (key in undone if same else _first(key) in touched)
                ]
                kept = _carried(thread["state"], before, after, keys)
                await self._set(thread["conversation_id"], state=kept)
            async with self.db.transaction() as conn:
                await store.mark_undone(conn, change_id, fields)
                change = await store.change(conn, change_id)
        assert change is not None
        await self._publish(kind, subject_id)
        return _view(change)

    async def _put_back(self, kind: str, subject_id: str, fields: Sequence[dict[str, Any]]) -> None:
        subject = self._subject(kind)
        done: list[dict[str, Any]] = []
        for field in sorted(fields, key=lambda f: _rank(f, "was")):
            try:
                await subject.put(subject_id, field["key"], field["was"])
            except Exception as exc:
                state = await self._state(kind, subject_id)
                tried = [*done, field]
                for other in sorted(reversed(tried), key=lambda f: _rank(f, "now")):
                    if _value(state, other["key"]) == other["now"]:
                        continue
                    try:
                        await subject.put(subject_id, other["key"], other["now"])
                    except Exception:
                        log.exception("setup: %s of %s is half undone", other["key"], subject_id)
                subject.tidy(subject_id, [f["key"] for f in tried if f["now"] is None])
                raise CannotUndo("refused", f"无法恢复「{field['title']}」：{exc}") from exc
            done.append(field)
        subject.tidy(subject_id, [f["key"] for f in fields if f["was"] is None])

    async def _publish(self, kind: str, subject_id: str) -> None:
        if self.live is not None:
            data = {"kind": kind, "subject_id": subject_id}
            await self.live.publish_now(TOPIC, "upsert", data)


def _value(state: State, key: str) -> Any:
    return state[key]["value"] if key in state else None


def _first(key: str) -> str:
    return key.partition("/")[0]


def _rank(field: dict[str, Any], side: str) -> int:
    """When a part is put as ``side`` has it, among the others."""
    if field["key"] == "link":
        return -1  # Refuses, so it comes before anything is done.
    if field[side] is not None:
        return 1
    # A file or chat that goes may be in the place of one that comes back.
    return 0 if _first(field["key"]) in ("file", "chat") else 2


def _carried(kept: State, before: State, after: State, keys: Iterable[str]) -> State:
    """``kept`` with what of ``keys`` is different between ``before`` and ``after``."""
    out = dict(kept)
    for key in keys:
        if _value(before, key) == _value(after, key):
            continue
        if key in after:
            out[key] = after[key]
        else:
            out.pop(key, None)
    return out


def _difference(before: State, after: State) -> list[dict[str, Any]]:
    out = []
    # In the order of ``after``: a state read back from its table has lost its own.
    for key in {**after, **before}:
        was, now = _value(before, key), _value(after, key)
        if was == now or all(side[key]["others"] for side in (before, after) if key in side):
            continue
        known = after.get(key) or before[key]
        shown = [side[key]["shown"] if key in side else known["absent"] for side in (before, after)]
        if shown[0] == shown[1]:
            shown[1] += "（已更改）"
        out.append(
            {
                "key": key,
                "title": known["title"],
                "before": shown[0],
                "after": shown[1],
                "long": known["long"],
                "was": was,
                "now": now,
            }
        )
    return out


def _view(row: store.Row) -> dict[str, Any]:
    """``SetupChange``."""
    shown = ("key", "title", "before", "after", "long", "not_restored")
    return {
        "id": row["id"],
        "session_id": row["conversation_id"],
        "at": row["at"].isoformat(),
        "undone": row["undone_at"] is not None,
        "fields": [{k: field[k] for k in shown if k in field} for field in row["fields"]],
    }
