"""The ``chats`` block: what the owner sees of a Bot's chats with others.

Most of them need nothing. This block finds the few that do: an answer the
person who asked seems unhappy with, and an open question to the owner. It
also says what people ask about, and lets the owner step in.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from prakta import Facade
from prakta.asks import Asks
from prakta.db import Database
from prakta.live import Live
from prakta.memories import Memories
from prakta.models import Models
from prakta.routing import Routing
from prakta.usage import Usage

from . import judge, store

log = logging.getLogger("prakta.chats")

#: The live topic; its data names the Bot.
TOPIC = "chats"
#: How long someone has to stop writing before their words are judged.
QUIET = 20.0
#: What one can still be unhappy with, and how soon one who does not call the
#: Bot by name must write for it to be about the answer.
REMEMBERED = timedelta(hours=24)
UNCALLED = timedelta(minutes=10)
#: Topics are sorted out this often, from at most so many people.
TOPICS_EVERY = 3600.0
TOPICS_FROM = 120
#: How much of a chat is judged.
LOG_LINES = 16


class Chats(Facade):
    """Invariants:

    * A model is asked about an answer only once the same person writes again
      after it: someone who writes once costs nothing.
    * What the owner says in a chat goes out as the Bot's message; the Bot
      learns of it with its next turn there.
    """

    dependencies = (Database, Live, Routing, Models, Asks, Memories, Usage)

    def __init__(
        self,
        db: Database,
        live: Live,
        routing: Routing,
        models: Models,
        asks: Asks,
        memories: Memories,
        usage: Usage,
        *,
        quiet: float = QUIET,
    ) -> None:
        self.db = db
        self.live = live
        self.routing = routing
        self.models = models
        self.asks = asks
        self.memories = memories
        self.usage = usage
        self._quiet = quiet
        self._judging: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._topics: asyncio.Task[None] | None = None
        routing.on_chat_message(self._on_message)

    async def start(self) -> None:
        self._topics = asyncio.create_task(self._sort_topics())

    async def stop(self) -> None:
        tasks = [*self._judging.values(), *([self._topics] if self._topics else [])]
        self._topics = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # -------------------------------------------------------------- reading

    async def overview(self, agent_id: str) -> dict[str, Any]:
        """Today at a glance: how many asked, what needs a look, where the
        Bot answers and what about."""
        people = await self._today(agent_id, limit=1000)
        states = await self._states(agent_id, people)
        async with self.db.connection() as conn:
            missed = await store.missed(conn, agent_id)
            topics = await store.topics(conn, agent_id, self._day())
        asks = await self._asks(agent_id)
        counts: dict[str, int] = {}
        for person in people:
            topic = topics.get((person["conversation_id"], person["sender_id"]))
            if topic:
                counts[topic] = counts.get(topic, 0) + 1
        messages: dict[str, int] = {}
        for person in people:
            key = person["conversation_id"]
            messages[key] = messages.get(key, 0) + person["messages"]
        return {
            "people": len(people),
            "answering": sum(state == "answering" for state in states.values()),
            "look": [
                *(
                    {
                        "kind": "ask",
                        "id": ask["id"],
                        "session_id": ask["session_id"],
                        "who": conversation["place"]["title"] or "",
                        "question": ask["title"],
                        "why": None,
                        "at": ask["created_at"],
                    }
                    for ask, conversation in asks
                ),
                *(
                    {
                        "kind": "missed",
                        "id": str(row["id"]),
                        "session_id": row["conversation_id"],
                        "who": row["who"],
                        "question": row["question"],
                        "why": row["why"] or None,
                        "at": row["at"].isoformat(),
                    }
                    for row in missed
                ),
            ],
            "places": [
                {
                    "binding": binding,
                    "today": sum(messages.get(s, 0) for s in binding["session_ids"]),
                }
                for binding in await self.routing.list_bindings(agent_id=agent_id)
            ],
            "topics": [
                {"name": name, "count": count}
                for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            ],
        }

    async def people(
        self, agent_id: str, *, query: str = "", topic: str = "", cursor: str = "", limit: int = 30
    ) -> dict[str, Any]:
        """``{items, next_cursor}``: who asked and what, the latest first.
        ``query`` looks at all times, ``topic`` at today."""
        before = datetime.fromisoformat(cursor) if cursor else None
        day = await self._topic_of(agent_id)
        if topic:
            found = [
                row
                for row in await self._today(agent_id, limit=1000)
                if day.get((row["conversation_id"], row["sender_id"])) == topic
                and (before is None or row["at"] < before)
            ][: limit + 1]
        else:
            found = await self.routing.askers(agent_id, query=query, before=before, limit=limit + 1)
        page = found[:limit]
        states = await self._states(agent_id, page)
        return {
            "items": [
                {
                    "session_id": row["conversation_id"],
                    "person_id": row["sender_id"],
                    "who": row["who"],
                    "chat": row["chat_title"] or None,
                    "chat_kind": row["chat_kind"] or "dm",
                    "channel": row["channel"],
                    "question": judge.one_line(row["question"]),
                    "at": row["at"].isoformat(),
                    "state": states[(row["conversation_id"], row["sender_id"])],
                    "topic": day.get((row["conversation_id"], row["sender_id"])),
                }
                for row in page
            ],
            "next_cursor": page[-1]["at"].isoformat() if len(found) > limit else None,
        }

    async def _states(
        self, agent_id: str, people: list[dict[str, Any]]
    ) -> dict[tuple[str, str], str]:
        waiting = {ask["session_id"] for ask, _ in await self._asks(agent_id)}
        busy = await self.routing.answering(row["conversation_id"] for row in people)
        async with self.db.connection() as conn:
            missed = {
                (row["conversation_id"], row["sender_id"])
                for row in await store.missed(conn, agent_id)
            }
        out = {}
        for row in people:
            key = (str(row["conversation_id"]), str(row["sender_id"]))
            if key[0] in waiting:
                out[key] = "waiting"
            elif key in missed:
                out[key] = "missed"
            else:
                out[key] = "answering" if key[0] in busy else "answered"
        return out

    async def _asks(self, agent_id: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """The questions to the owner still open in this Bot's chats."""
        out = []
        for ask in await self.asks.list_open():
            with contextlib.suppress(KeyError):
                conversation = await self.routing.conversation(str(ask["session_id"]))
                if conversation["agent_id"] == agent_id and conversation["place_kind"] == "chat":
                    out.append((ask, conversation))
        return out

    # --------------------------------------------------------- stepping in

    async def dismiss(self, missed_id: int) -> None:
        """The owner had a look. Raises ``KeyError`` when it is gone."""
        async with self.db.transaction() as conn:
            agent_id = await store.settle(conn, missed_id=missed_id)
        if agent_id is None:
            raise KeyError(f"no missed answer {missed_id}")
        await self._publish(agent_id)

    async def say(self, session_id: str, text: str) -> None:
        """Post the owner's words into the chat as the Bot's own."""
        text = text.strip()
        if not text:
            raise ValueError("there is nothing to say")
        conversation = await self.routing.conversation(session_id)
        await self.routing.post_to_chat(conversation_id=conversation["id"], text=text)
        await self.routing.note(
            conversation["id"], f"Your owner answered in this chat in your name:\n{text}"
        )
        async with self.db.transaction() as conn:
            await store.settle(conn, conversation_id=conversation["id"])
        await self._publish(conversation["agent_id"])

    async def correct(
        self, session_id: str, right: str, *, question: str = "", wrong: str = "", send: bool
    ) -> dict[str, Any]:
        """An answer was wrong: have the Bot remember the right one and, with
        ``send``, tell the chat. Returns the memory."""
        conversation = await self.routing.conversation(session_id)
        if conversation["place_kind"] != "chat":
            raise ValueError("only an answer in a chat with others can be corrected")
        parts = [right.strip()]
        if question.strip():
            parts.append(f"**When asked:** {judge.one_line(question)}")
        if wrong.strip():
            parts.append(f"**Not this, as answered before:** {judge.one_line(wrong)}")
        memory = await self.memories.create(
            conversation["agent_id"], "\n\n".join(parts), kind="feedback"
        )
        if send:
            await self.say(session_id, right)
        else:
            async with self.db.transaction() as conn:
                await store.settle(conn, conversation_id=conversation["id"])
            await self._publish(conversation["agent_id"])
        return memory

    async def give_up_agent(self, agent_id: str) -> None:
        async with self.db.transaction() as conn:
            await store.forget_agent(conn, agent_id)

    # ------------------------------------------------------ missed answers

    def _on_message(self, conversation_id: str, sender_id: str) -> None:
        key = (conversation_id, sender_id)
        before = self._judging.get(key)
        if before is not None:
            before.cancel()
        task = self._judging[key] = asyncio.create_task(self._judge(*key))
        task.add_done_callback(
            lambda done: self._judging.pop(key, None) if self._judging.get(key) is done else None
        )

    async def _judge(self, conversation_id: str, sender_id: str) -> None:
        await asyncio.sleep(self._quiet)
        try:
            said = await self.routing.chat_log(conversation_id, limit=LOG_LINES)
            asked = _answered_before(said, sender_id)
            if asked is None:
                return
            answer = await self.models.complete(
                judge.MISSED,
                judge.chat_text(said, asked["who"]),
                schema=judge.MISSED_SCHEMA,
            )
            why = judge.read_missed(answer)
            agent_id = (await self.routing.conversation(conversation_id))["agent_id"]
            async with self.db.transaction() as conn:
                if why is None:
                    if (
                        await store.settle(
                            conn, conversation_id=conversation_id, sender_id=sender_id
                        )
                        is None
                    ):
                        return
                else:
                    await store.note_missed(
                        conn,
                        {
                            "agent_id": agent_id,
                            "conversation_id": conversation_id,
                            "sender_id": sender_id,
                            "who": asked["who"],
                            "question": judge.one_line(asked["text"]),
                            "why": why,
                        },
                    )
            await self._publish(agent_id)
        except LookupError as exc:
            log.debug("chats: nobody judges the answers in %s: %s", conversation_id, exc)
        except Exception as exc:  # noqa: BLE001 -- a hint for the owner; the chat goes on
            log.warning("chats: judging an answer in %s failed: %s", conversation_id, exc)

    # -------------------------------------------------------------- topics

    async def _sort_topics(self) -> None:
        while True:
            try:
                for binding_agent in {b["agent_id"] for b in await self.routing.list_bindings()}:
                    await self.sort_topics(binding_agent)
            except Exception:
                log.exception("chats: sorting topics failed")
            await asyncio.sleep(TOPICS_EVERY)

    async def sort_topics(self, agent_id: str) -> None:
        """Sort today's questions into topics, if someone new asked."""
        people = await self._today(agent_id, limit=TOPICS_FROM)
        known = await self._topic_of(agent_id)
        keys = [(str(row["conversation_id"]), str(row["sender_id"])) for row in people]
        if not people or all(key in known for key in keys):
            return
        try:
            answer = await self.models.complete(
                judge.TOPICS,
                judge.questions_text(
                    [row["question"] for row in people], sorted(set(known.values()))
                ),
                schema=judge.TOPICS_SCHEMA,
                timeout=60,
            )
        except Exception as exc:  # noqa: BLE001 -- tried again in an hour
            log.warning("chats: sorting the topics of %s failed: %s", agent_id, exc)
            return
        found = judge.read_topics(answer, len(people))
        async with self.db.transaction() as conn:
            await store.set_topics(
                conn, agent_id, self._day(), [(*keys[at], name) for at, name in found.items()]
            )
        await self._publish(agent_id)

    # -------------------------------------------------------------- helpers

    def _day(self) -> date:
        return datetime.now(self.usage.tz).date()

    async def _today(self, agent_id: str, *, limit: int) -> list[dict[str, Any]]:
        since = datetime.combine(self._day(), time(), self.usage.tz).astimezone(UTC)
        return await self.routing.askers(agent_id, since=since, limit=limit)

    async def _topic_of(self, agent_id: str) -> dict[tuple[str, str], str]:
        async with self.db.connection() as conn:
            return await store.topics(conn, agent_id, self._day())

    async def _publish(self, agent_id: str) -> None:
        await self.live.publish_now(TOPIC, "upsert", {"agent_id": agent_id})


def _answered_before(said: list[dict[str, Any]], sender_id: str) -> dict[str, Any] | None:
    """What a person had asked when they write again after an answer, or
    ``None`` when their last words say nothing about one."""
    last = next((i for i in reversed(range(len(said))) if said[i]["sender_id"] == sender_id), None)
    if last is None or said[last]["bot"]:
        return None
    answer = next((i for i in reversed(range(last)) if said[i]["bot"]), None)
    if answer is None:
        return None
    asked = next(
        (
            one
            for one in reversed(said[:answer])
            if not one["bot"] and one["sender_id"] == sender_id and one["asked"]
        ),
        None,
    )
    since = said[last]["at"] - said[answer]["at"]
    if asked is None or since > (REMEMBERED if said[last]["asked"] else UNCALLED):
        return None
    return asked
