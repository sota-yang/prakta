"""Seed step: Conversations replayed through routing, noeta and the workers.

Every world conversation becomes a real one. Each message from outside the
agent (a chat message, the owner, a schedule) is delivered for real and the
turn it wakes runs in noeta against the replay model, which answers with the
world's next agent messages: what the agent said, its tool steps (their
output comes from the world, see ``runtime``), the workers it started (the
replaying workers), what it told another agent, the questions it asked the
owner. A worker's report and another agent's answer come back by themselves
and wake the turns the world shows after them.

Wakes go one at a time in world order; each settles (the turn, the workers
it started and the turns they wake) before the next. Conversations are
replayed in the order of their first message, so the cross-agent exchange
(the assistant asking relaydesk support about 502) finds the fix already done.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import prakta_sdk
from prakta.workers import START_ACTION
from prakta_demo.demo_worker import DemoWorker
from prakta_demo.replay import MODEL
from prakta_demo.runtime import STEPS
from prakta_demo.world import Seed

#: World channel ids -> the channel names the chat plugins register.
CHANNELS = {"tg": "telegram", "tg-own": "telegram_own", "fs": "feishu", "fs-own": "feishu_own"}
#: How long one wake (with the work it starts) may take to settle.
SETTLE_TIMEOUT = 90.0
#: World tool names the demo agents call as themselves; any other world tool
#: step is replayed as a shell command (its output comes from the world).
OWN_TOOLS = {"Bash"}


@dataclass
class Wake:
    """A message from outside the agent and the agent messages after it."""

    kind: str  # channel.in | owner.say | schedule | child.ended | inbox
    message: dict[str, Any]
    replies: list[dict[str, Any]] = field(default_factory=list)
    conversation: str = ""
    at: str = ""


def wakes(conversation: dict[str, Any]) -> list[Wake]:
    cid = str(conversation["id"])
    at = str(conversation.get("time_at") or "")
    out: list[Wake] = []
    for message in conversation["messages"]:
        kind = message["kind"]
        if kind in ("channel.in", "owner.say", "child.ended", "inbox"):
            out.append(Wake(kind, message, conversation=cid, at=str(message.get("at") or at)))
        elif kind in ("day", "note"):
            continue
        elif out:
            out[-1].replies.append(message)
        else:
            # The agent spoke first: one of its schedules woke it.
            first = str(message.get("at") or at)
            out.append(Wake("schedule", {"kind": "schedule"}, [message], cid, first))
    return out


def timeline(conversations: list[dict[str, Any]]) -> list[Wake]:
    """Every conversation's wakes in world time order (a conversation's own
    order kept on equal times)."""
    cut = [wake for conversation in conversations for wake in wakes(conversation)]
    return sorted(cut, key=lambda wake: wake.at)


def _fill_done_replies(world: dict[str, Any], conversations: dict[str, dict[str, Any]]) -> None:
    """Some ``done_log`` rows reference a one-inbound private chat whose
    recorded messages stop at the incoming line; the completion text lives
    only in the done log. Append it so the replayed turn finishes and the
    "今天做完" count matches the world."""
    for row in world.get("done_log") or []:
        # Only the world's "今天" rows belong to the overview's today group;
        # older rows (e.g. the 12-15 sonnet item) stay in yesterday/earlier.
        if str(row.get("day") or "") != "今天":
            continue
        session_id = str(row.get("session_id") or "")
        conversation = conversations.get(session_id)
        if conversation is None:
            continue
        messages = conversation.setdefault("messages", [])
        if any(m.get("kind") in ("say", "channel.out") for m in messages):
            continue
        at = str(row.get("at") or "")
        messages.append(
            {
                "id": f"{session_id}#done",
                "seq": len(messages) + 1,
                "kind": "say",
                "text": str(row.get("result") or row.get("title") or ""),
                "t": str(row.get("t") or ""),
                "at": at,
            }
        )


def _tool_call(step: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    tool = str(step.get("tool") or "Bash")
    args = str(step.get("args") or "")
    if tool in OWN_TOOLS:
        return tool, {"command": args}
    return "Bash", {"command": f"{tool} {args}".strip(), "description": f"{tool} {args}".strip()}


@dataclass
class Replay:
    seed: Seed
    workers: dict[str, DemoWorker]
    people: dict[str, dict[str, Any]]
    asks: dict[str, dict[str, Any]]
    sessions: dict[str, dict[str, Any]]
    conversations: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: World conversations whose turn stays running on a live tool step.
    live: set[str] = field(default_factory=set)
    #: World conversation id -> real conversation id, as delivered.
    real: dict[str, str] = field(default_factory=dict)
    #: Wakes not replayed yet, in world time order.
    pending: list[Wake] = field(default_factory=list)

    def queue(
        self,
        agent: str,
        replies: list[dict[str, Any]],
        *,
        conversation: str,
        posts: bool = False,
    ) -> None:
        """Queue the model calls one turn makes, ending with its last words.
        ``posts``: the turn was not woken from the chat, so what the world
        shows sent there goes out with ``post_to_chat``."""
        said: list[str] = []
        for message in replies:
            kind = message["kind"]
            if kind == "channel.out" and posts:
                text = "\n\n".join(said)
                said.clear()
                MODEL.call("post_to_chat", {"text": str(message["text"])}, text, agent=agent)
                continue
            if kind in ("say", "channel.out"):
                said.append(str(message["text"]))
                continue
            if kind == "wait" and self.asks[str(message["ask_id"])]["session_id"] != conversation:
                continue  # another conversation's ask, shown here as a reminder
            text = "\n\n".join(said)
            said.clear()
            if kind == "tool":
                calls = [_tool_call(step) for step in message.get("steps") or []]
                for (name, arguments), step in zip(calls, message.get("steps") or [], strict=True):
                    STEPS.add(name, arguments, str(step.get("output") or ""))
                MODEL.calls(calls, text, agent=agent)
                if message.get("live"):
                    # Its last step is still running in the world: the turn
                    # stops there, with no reply after it.
                    name, arguments = calls[-1]
                    if name == "Bash":
                        STEPS.live.add(str(arguments["command"]))
                    self.live.add(conversation)
                    return
            elif kind == "spawn":
                MODEL.call("WorkerStart", self.worker_start(message), text, agent=agent)
            elif kind == "send":
                arguments = {"agent": str(message["to_agent"]), "message": str(message["text"])}
                MODEL.call("tell_agent", arguments, text, agent=agent)
                self.queue_exchange(conversation, message)
            elif kind == "wait":
                # The question returns at once; the turn ends quietly after it
                # and the owner's answer comes back as a message.
                MODEL.call("ask_owner", self.ask(str(message["ask_id"])), text, agent=agent)
                MODEL.say("", agent=agent)
                return
            elif text:
                said.append(text)
        MODEL.say("\n\n".join(said), agent=agent)

    def queue_exchange(self, conversation: str, send: dict[str, Any]) -> None:
        """Another agent is told something: queue its answer (its world
        ``send`` back, or its words) and the turn the answer wakes here."""
        other, target = str(send["to_agent"]), str(send["to_session"])
        received = self.take_wake(target, "inbox", lambda m: m.get("from_session") == conversation)
        if received is not None:
            answers = [str(m["text"]) for m in received.replies if m["kind"] in ("send", "say")]
            MODEL.say("\n\n".join(answers), agent=other)
        back = self.take_wake(conversation, "inbox", lambda m: m.get("from_session") == target)
        if back is not None:
            agent = str(self.conversations[conversation]["agent_id"])
            self.queue(agent, back.replies, conversation=conversation, posts=True)

    def take_wake(
        self, conversation: str, kind: str, match: Callable[[dict[str, Any]], bool]
    ) -> Wake | None:
        for wake in self.pending:
            if wake.conversation == conversation and wake.kind == kind and match(wake.message):
                self.pending.remove(wake)
                return wake
        return None

    def worker_start(self, message: dict[str, Any]) -> dict[str, Any]:
        session_id = str(message["child_session"])
        session = self.sessions[session_id]
        world_worker = str(session.get("worker") or "cc")
        return {
            "worker": self.workers[world_worker].name,
            "project": self.seed.real(str(session["project_id"])),
            "branch": str(session["branch"]),
            "title": str(session.get("title") or session["branch"]),
            # No marker: the demo worker selects the world session by its
            # branch + worker, so the tag never reaches stored prompt text.
            "prompt": str(message["text_derived_from_child_brief"]),
            "read_only": world_worker == "codex",
        }

    def ask(self, ask_id: str) -> dict[str, Any]:
        ask = self.asks[ask_id]
        arguments: dict[str, Any] = {
            "question": str(ask["question"]),
            "header": str(ask.get("title") or "问题")[:12],
            "options": [{"label": str(o), "description": ""} for o in ask["options"]],
            "facts": [{"label": f["label"], "text": f["text"]} for f in ask.get("facts") or []],
        }
        if ask.get("draft"):
            arguments["draft"] = str(ask["draft"])
        if ask.get("quote"):
            arguments["quote"] = {"from": ask["quote"]["from"], "text": ask["quote"]["text"]}
        for action in ask.get("extra_actions") or []:
            pane = action.get("open_pane") or {}
            if pane.get("tab") == "diff" and pane.get("session_id"):
                arguments["diff_session"] = str(pane["session_id"])
        return arguments

    def inbound(
        self, conversation: dict[str, Any], message: dict[str, Any], *, mentions: bool = True
    ) -> prakta_sdk.InboundMessage:
        person_id = str(message.get("from_person") or "")
        person = self.people.get(person_id, {})
        group = bool(conversation.get("is_group"))
        return prakta_sdk.InboundMessage(
            channel=CHANNELS[str(conversation["channel"])],
            chat_id=_chat_id(conversation) if group else person_id,
            chat_title=_chat_title(conversation),
            chat_kind="group" if group else "dm",
            sender_id=person_id,
            sender_name=str(person.get("display_name") or message.get("from") or person_id),
            text=str(message["text"]),
            message_id=str(message["id"]),
            mentions_bot=mentions,
            at=str(message.get("at") or ""),
        )


def _chat_id(conversation: dict[str, Any]) -> str:
    return str(conversation.get("chat_id") or conversation["id"])


WAKE_MODES = {"每条都看": "all", "@ 它": "at"}


async def seed_bindings(replay: Replay) -> None:
    """The world's bindings. The world's own-account Feishu rule reads "你写了
    /ai 的", yet work answers plain DMs there (the prototype's data); those
    people get an allowlist binding of their own so routing agrees."""
    world = replay.seed.world
    conversations = {str(c["id"]): c for c in world["conversations"]}
    routing = replay.seed.container.routing
    for binding in world["bindings"]:
        sessions = [
            conversations[i] for i in binding.get("session_ids") or [] if i in conversations
        ]
        data: dict[str, Any] = {
            "channel": CHANNELS.get(str(binding["channel"]), str(binding["channel"])),
            "match_type": str(binding["match_type"]),
            "match": str(binding.get("match") or ""),
            "agent_id": str(binding["agent_id"]),
        }
        if binding.get("wake_mode"):
            data["wake_mode"] = WAKE_MODES.get(str(binding["wake_mode"]), "at")
        if data["match_type"] == "group":
            data["chat_id"] = _chat_id(sessions[0])
            data["chat_title"] = _chat_title(sessions[0])
        if data["match_type"] == "allowlist_dms":
            data["allowlist"] = [_person(c) for c in sessions]
        await routing.upsert_binding(data)
        if data["match_type"] == "owner_slash_ai" and str(binding["channel"]) == "fs-own":
            people = [_person(c) for c in sessions]
            await routing.upsert_binding(
                {
                    "channel": data["channel"],
                    "match_type": "allowlist_dms",
                    "match": f"名单里的 {len(people)} 个私聊",
                    "agent_id": data["agent_id"],
                    "allowlist": people,
                }
            )


def _person(conversation: dict[str, Any]) -> str:
    first = next(m for m in conversation["messages"] if m["kind"] == "channel.in")
    return str(first.get("from_person") or "")


def _chat_title(conversation: dict[str, Any]) -> str:
    return str(conversation["title"]).removeprefix("群「").removesuffix("」")


async def _until(check: Callable[[], Awaitable[bool]], timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while not await check():
        if MODEL.errors:
            raise RuntimeError(f"replaying {what}: {MODEL.errors[0]}")
        if time.monotonic() > deadline:
            raise TimeoutError(f"replaying {what} did not settle ({MODEL.pending()} replies left)")
        await asyncio.sleep(0.05)


async def _settled(replay: Replay) -> bool:
    """Every reply queued for this wake was taken and nothing still runs."""
    if MODEL.pending():
        return False
    if not all(worker.settled() for worker in replay.workers.values()):
        return False
    container = replay.seed.container
    staying = {replay.real[c] for c in replay.live if c in replay.real}
    for conversation in await container.routing.conversations():
        task = conversation.get("current_task_id")
        if conversation["id"] in staying or not task:
            continue
        if (await container.noeta_host.task_row(str(task))).status == "running":
            return False
    for session in await container.workers.list_sessions():
        if session.get("state") == "running" and not _held(replay, session):
            return False
    return True


def _held(replay: Replay, session: dict[str, Any]) -> bool:
    """A worker session waiting at its report gate counts as settled."""
    worker = next((w for w in replay.workers.values() if w.name == session.get("worker")), None)
    return worker is not None and worker.settled()


async def _deliver(replay: Replay, conversation: dict[str, Any], wake: Wake) -> None:
    container = replay.seed.container
    routing = container.routing
    agent_id = str(conversation["agent_id"])
    if wake.kind == "channel.in":
        await routing.inbound(replay.inbound(conversation, wake.message))
    elif wake.kind == "owner.say":
        await routing.owner_message(str(wake.message["text"]), agent_id=agent_id)
    elif wake.kind == "schedule":
        world_schedule = _schedule_of(replay, conversation)
        job = conversation.get("kind") == "job"
        target = "" if job else str((await routing.owner_dm(agent_id))["id"])
        await routing.deliver_scheduled(
            schedule_id=replay.seed.ids.get(str(world_schedule["id"]), str(world_schedule["id"])),
            agent_id=agent_id,
            text=str(world_schedule["title"]),
            session_id=target,
        )
    # child.ended / inbox: the worker's report or the other agent's answer
    # arrives by itself (a report once released, see replay_conversation).


def _schedule_of(replay: Replay, conversation: dict[str, Any]) -> dict[str, Any]:
    """The world schedule that wakes ``conversation`` (its own, else the
    agent's first one)."""
    schedules = replay.seed.world["schedules"]
    own = [s for s in schedules if conversation["id"] in (s.get("session_ids") or [])]
    if conversation.get("schedule_id"):
        own = [s for s in schedules if s["id"] == conversation["schedule_id"]] or own
    return (own or [s for s in schedules if s["agent_id"] == conversation["agent_id"]])[0]


async def _conversation_id(replay: Replay, conversation: dict[str, Any]) -> str | None:
    routing = replay.seed.container.routing
    agent_id = str(conversation["agent_id"])
    first = next((m for m in conversation["messages"] if m["kind"] == "channel.in"), None)
    if first is not None:
        route = await routing.resolve(replay.inbound(conversation, first))
        return str(route["conversation_id"]) if route else None
    if conversation.get("kind") == "job":
        world_schedule = _schedule_of(replay, conversation)
        name = f"schedule-{replay.seed.ids.get(str(world_schedule['id']), '')}"
        title = str(world_schedule["title"])
        return str((await routing.job_conversation(agent_id, name, title=title))["id"])
    return str((await routing.owner_dm(agent_id))["id"])


async def _wakes(replay: Replay, conversation: dict[str, Any], wake: Wake) -> bool:
    """Whether the world shows the agent woken: it answered, or the chat
    wakes it on every message whether or not it answers."""
    routing = replay.seed.container.routing
    quiet = replay.inbound(conversation, wake.message, mentions=False)
    route = await routing.resolve(quiet)
    if route is None:
        raise LookupError(f"no binding routes {conversation['id']} ({quiet.channel})")
    return bool(route["wakes"]) or bool(wake.replies)


async def replay_wake(replay: Replay, wake: Wake) -> None:
    conversation = replay.conversations[wake.conversation]
    agent_id = str(conversation["agent_id"])
    replay.seed.marks.append((time.time(), wake.at))
    real = await _conversation_id(replay, conversation)
    if real:
        replay.real[wake.conversation] = real
    if wake.kind == "channel.in" and not await _wakes(replay, conversation, wake):
        # Group background (nobody @-ed the agent): it waits for a wake.
        await replay.seed.container.routing.inbound(
            replay.inbound(conversation, wake.message, mentions=False)
        )
        return
    replay.queue(
        agent_id, wake.replies, conversation=wake.conversation, posts=wake.kind != "channel.in"
    )
    if wake.kind == "child.ended":
        session = replay.sessions[str(wake.message["child_session"])]
        replay.workers[str(session.get("worker") or "cc")].release(str(session["id"]))
    else:
        await _deliver(replay, conversation, wake)
    await _until(
        lambda: _settled(replay),
        SETTLE_TIMEOUT,
        f"{wake.conversation} at {wake.message.get('id', wake.kind)}",
    )
    if real and await _approve_starts(replay, real, agent_id):
        await _until(lambda: _settled(replay), SETTLE_TIMEOUT, f"{wake.conversation} approval")


async def _approve_starts(replay: Replay, conversation_id: str, agent_id: str) -> bool:
    """The owner approves the workers an agent asked to start from a chat
    with outsiders, as the world shows them started. The approval wakes the
    agent once more; it stays silent."""
    asks = replay.seed.container.asks
    approved = False
    for ask in await asks.list_open(session_id=conversation_id):
        if (await asks.raw(ask["id"]))["detail"].get("kind") != START_ACTION:
            continue
        MODEL.say("", agent=agent_id)
        await asks.answer(ask["id"], picked_index=0)
        approved = True
    return approved


async def seed(seed: Seed) -> None:
    """Needs ``runtime.prepare(container, hold_ends=True)`` before the
    container started and ``runtime.connect`` after (the CLI does both)."""
    workers = seed.workers
    if not workers:
        raise RuntimeError("chats needs runtime.prepare(container, hold_ends=True) first")
    replay = Replay(
        seed=seed,
        workers=workers,
        people={str(p["id"]): p for p in seed.world["people"]},
        asks={str(a["id"]): a for a in seed.world["asks"]},
        sessions={str(s["id"]): s for s in seed.world["worker_sessions"]},
    )
    replay.conversations = {str(c["id"]): c for c in seed.world["conversations"]}
    _fill_done_replies(seed.world, replay.conversations)
    replay.pending = timeline(list(replay.conversations.values()))
    await seed_bindings(replay)
    MODEL.strict = True
    try:
        while replay.pending:
            await replay_wake(replay, replay.pending.pop(0))
    finally:
        MODEL.strict = False
    for world_id, conversation in replay.conversations.items():
        conversation_id = await _conversation_id(replay, conversation)
        if conversation_id:
            seed.ids[world_id] = conversation_id
