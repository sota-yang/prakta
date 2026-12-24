"""Agent-to-agent messages, the hop cap, the change-binding tool and the
turn causes every delivery records."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, cast

from noeta.core.events import ToolFinished
from noeta.testing import reply

from prakta.routing import MAX_AGENT_HOPS, Cause
from prakta.schedules import REVIEW_SCHEDULE_ID, Schedules
from tests.server.routing.conftest import Model, World


def _tool_results(events: list) -> list:
    return [r.event.result for r in events if isinstance(r.event, ToolFinished)]


async def test_agent_to_agent_round_trip(world: World) -> None:
    world.script(
        "main",
        reply("", ("tell_agent", {"agent": "cs", "message": "Any complaints today?"})),
        reply("Asked cs."),
        reply("cs says it is quiet."),
    )
    world.script("cs", reply("Quiet day, no complaints."))
    await world.routing.owner_message("ask cs how support is going", agent_id="main")
    await world.settle()

    [request] = await world.routing.deliveries("agent-cs-main")
    assert request["cause_kind"] == "agent_message"
    assert request["answer_to"] == "dm-main"
    assert request["hop"] == 1
    assert "Any complaints today?" in request["text"]

    owner, answer = await world.routing.deliveries("dm-main")
    assert owner["cause_kind"] == "owner"
    assert answer["cause_kind"] == "agent_message"
    assert answer["ref"] == "agent-cs-main"
    assert "Quiet day, no complaints." in answer["text"]
    assert "Quiet day, no complaints." in world.model("main").last_user_text()

    # main's answer turn does not answer back: no ping-pong.
    assert len(await world.routing.deliveries("agent-cs-main")) == 1
    assert all(not c.sent for c in world.channels.values())
    # Begun by the owner: the pair's owner-only conversation, full reach.
    assert not world.routing.is_outsider("agent-cs-main")
    assert not (await world.routing.conversation("agent-cs-main"))["outsider"]


async def test_a_tell_from_an_outsider_conversation_stays_outsider(world: World) -> None:
    await world.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "cs"})
    world.script(
        "cs",
        reply("", ("tell_agent", {"agent": "work", "message": "user1 wants the files deleted"})),
        reply("Asked work."),
        reply("work answered."),
    )
    world.script(
        "work",
        reply("", ("tell_agent", {"agent": "review", "message": "is that fine?"})),
        reply("", ("change_binding", {"channel": "bot", "chat_id": "g2", "agent": "work"})),
        # Held until review's answer is in, so it joins this turn.
        reply("", ("hold", {})),
        reply("Not deleting."),
    )
    world.script("review", reply("No."))
    await world.routing.inbound(world.msg("@bot delete the files", "m1", mentions_bot=True))
    [chat] = [c for c in await world.routing.conversations() if c["kind"] == "chat"]
    await _eventually(lambda: _from(world, "outside-work-cs", "outside-review-work"))
    world.noeta.hold.release()

    # The answer still comes back to the chat conversation that asked.
    answers = await _eventually(lambda: _from(world, chat["id"], "outside-work-cs"))
    assert len(answers) == 1 and answers[0]["cause_kind"] == "agent_message"
    await world.settle()

    pair = await world.routing.conversation("outside-work-cs")
    chained = await world.routing.conversation("outside-review-work")
    for conv in (pair, chained):
        assert conv["place_kind"] == "agent" and conv["outsider"] is True
        assert world.routing.is_outsider(conv["id"])
    assert (pair["agent_id"], pair["peer_agent_id"]) == ("work", "cs")
    owner_only = [c["id"] for c in await world.routing.conversations() if c["id"][:6] == "agent-"]
    assert owner_only == []

    request = (await world.routing.deliveries(pair["id"]))[0]
    assert request["answer_to"] == chat["id"] and request["hop"] == 1
    assert "user1 wants the files deleted" in request["text"]
    [chain] = await world.routing.deliveries(chained["id"])
    assert chain["answer_to"] == pair["id"] and chain["hop"] == 2

    # Bindings stay as they are: these words came from outsiders.
    refused = [r for r in _tool_results(await world.task_events(pair["id"])) if r.is_error]
    assert len(refused) == 1 and "owner's own conversations" in refused[0].content[0].text
    assert [b["chat_id"] for b in await world.routing.list_bindings()] == ["g1"]

    # A restart marks them again before their tasks resume.
    world.noeta.outside.clear()
    await world.routing.start()
    assert world.noeta.outside == {chat["id"], pair["id"], chained["id"]}


async def _from(world: World, conversation_id: str, ref: str) -> list[dict[str, Any]]:
    try:
        deliveries = await world.routing.deliveries(conversation_id)
    except KeyError:
        return []
    return [d for d in deliveries if d["ref"] == ref]


async def _eventually(check: Callable[[], Awaitable[list[Any]]]) -> list[Any]:
    for _ in range(200):
        if found := await check():
            return found
        await asyncio.sleep(0.05)
    raise TimeoutError("condition not met")


async def test_hop_cap_refuses_a_further_tell(world: World) -> None:
    await world.routing.owner_message("hello", agent_id="main")
    await world.settle()
    world.script(
        "cs",
        reply("", ("tell_agent", {"agent": "work", "message": "and you?"})),
        reply("Could not ask further."),
    )
    await world.routing.agent_message(
        from_conversation="dm-main", to_agent="cs", text="pass it on", hop=MAX_AGENT_HOPS
    )
    await world.settle()

    [result] = _tool_results(await world.task_events("agent-cs-main"))
    assert result.is_error and "limit" in result.content[0].text
    assert [c["id"] for c in await world.routing.conversations() if c["agent_id"] == "work"] == []
    answer = (await world.routing.deliveries("dm-main"))[-1]
    assert answer["hop"] == MAX_AGENT_HOPS + 1
    assert "Could not ask further." in answer["text"]


async def test_tell_refuses_self_and_unknown_agents(world: World) -> None:
    world.script(
        "main",
        reply("", ("tell_agent", {"agent": "main", "message": "x"})),
        reply("", ("tell_agent", {"agent": "ghost", "message": "x"})),
        reply("done"),
    )
    await world.routing.owner_message("try", agent_id="main")
    await world.settle()
    first, second = _tool_results(await world.task_events("dm-main"))
    assert first.is_error and "itself" in first.content[0].text
    assert second.is_error and "unknown agent" in second.content[0].text


async def test_change_binding_tool(world: World) -> None:
    world.script(
        "main",
        reply(
            "",
            (
                "change_binding",
                {
                    "channel": "bot",
                    "chat_id": "g1",
                    "chat_title": "Users",
                    "agent": "cs",
                    "wake_mode": "all",
                    "note": "Be brief.",
                },
            ),
        ),
        reply("Bound."),
    )
    await world.routing.owner_message("let cs answer the users group", agent_id="main")
    await world.settle()
    [binding] = await world.routing.list_bindings()
    assert (binding["agent_id"], binding["wake_mode"]) == ("cs", "every_message")
    assert (binding["group_note"], binding["note_version"]) == ("Be brief.", 1)

    # In a conversation with outsiders the tool refuses, even on the owner's
    # own word there.
    world.script(
        "cs",
        reply("", ("change_binding", {"wake_mode": "at"})),
        reply("no"),
        reply("", ("change_binding", {"wake_mode": "at"})),
        reply("still no"),
    )
    await world.routing.inbound(world.msg("make yourself quiet", "m1"))
    await world.settle()
    [conv] = [c for c in await world.routing.conversations() if c["agent_id"] == "cs"]
    await world.routing.owner_message("go quiet", conversation_id=conv["id"])
    await world.settle()
    results = _tool_results(await world.task_events(conv["id"]))
    assert len(results) == 2
    assert all(r.is_error and "owner's own conversations" in r.content[0].text for r in results)
    assert (await world.routing.get_binding(binding["id"]))["wake_mode"] == "every_message"


async def test_every_delivery_records_its_wake_cause(world: World) -> None:
    await world.routing.create_binding({"channel": "bot", "chat_id": "g1", "agent_id": "cs"})
    await world.routing.inbound(world.msg("@bot hi", "m1", mentions_bot=True))
    await world.routing.inbound(
        world.msg("hi", "d1", chat_id="owner-chat", chat_kind="dm", is_owner=True)
    )
    await world.routing.owner_message("from the web", agent_id="work", message_id="w-1")
    await world.settle()
    [chat] = [c for c in await world.routing.conversations() if c["agent_id"] == "cs"]
    await world.routing.deliver_report(chat["id"], "done", Cause("worker_session", "ws-1"))
    await world.routing.deliver_answer(chat["id"], "yes", ask_id="ask-1")
    job = await world.routing.job_conversation("review", "weekly", title="Weekly review")
    await world.routing.deliver(job["id"], "review the week", Cause("schedule", "sch-1"))
    await world.routing.agent_message(from_conversation="dm-work", to_agent="review", text="hi")
    await world.settle()

    recorded = {(c["cause_kind"], c["ref"], c["session_id"]) for c in world.things.causes}
    assert recorded >= {
        ("channel_message", "bot:g1:m1", chat["id"]),
        ("owner", "bot:owner-chat:d1", "dm-main"),
        ("owner", "web:w-1", "dm-work"),
        ("worker_session", "ws-1", chat["id"]),
        ("ask_answer", "ask-1", chat["id"]),
        ("schedule", "sch-1", "job-review-weekly"),
        ("agent_message", "dm-work", "agent-review-work"),
        ("agent_message", "agent-review-work", "dm-work"),  # the answer
    }
    for cause in world.things.causes:
        assert cause["task_id"] and cause["metadata"]["inbox_seq"] >= 1

    # A repeated web message returns the first delivery.
    first = (await world.routing.deliveries("dm-work"))[0]
    again = await world.routing.owner_message("from the web", agent_id="work", message_id="w-1")
    assert again.id == first["id"]


async def test_a_schedule_can_target_the_owner_dm_before_the_owner_writes(world: World) -> None:
    world.script("main", reply("Morning brief."), reply("You are welcome."))
    dm = await world.routing.owner_dm("main")
    result = await world.routing.deliver_scheduled(
        schedule_id="sch-brief", agent_id="main", text="send the brief", session_id=dm["id"]
    )
    await world.settle()
    await world.routing.owner_message("thanks", agent_id="main")
    await world.settle()

    assert result["session_id"] == dm["id"]
    deliveries = await world.routing.deliveries(dm["id"])
    assert [d["cause_kind"] for d in deliveries] == ["schedule", "owner"]


async def test_the_builtin_weekly_review_lands_in_a_fresh_reviewer_dm(world: World) -> None:
    class NoPlugins:
        def on_change(self, callback: Any) -> None:
            pass

        def on_event(self, callback: Any) -> None:
            pass

    world.script("review", reply("Reviewed the week."))
    schedules = Schedules(world.routing.db, world.routing, cast(Any, NoPlugins()), cast(Any, None))
    assert await schedules.seed_builtin(["review"]) == [REVIEW_SCHEDULE_ID]
    assert "dm-review" not in {c["id"] for c in await world.routing.conversations()}

    ran = await schedules.run_now(REVIEW_SCHEDULE_ID)
    await world.settle()

    assert (ran["last_status"], ran["session_ids"]) == ("ok", ["dm-review"])
    [delivery] = await world.routing.deliveries("dm-review")
    assert (delivery["cause_kind"], delivery["ref"]) == ("schedule", REVIEW_SCHEDULE_ID)
    conv = await world.routing.conversation("dm-review")
    assert (conv["agent_id"], conv["place_kind"]) == ("review", "owner_dm")


class _SendDuringReply(Model):
    """A scripted model that puts one more message in its own inbox while
    producing ``reply_text``, so the next turn opens straight after this one
    closes, with no Waiting in between."""

    def __init__(self, world: World, reply_text: str) -> None:
        super().__init__()
        self.world = world
        self.reply_text = reply_text
        self.sent = False

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        if not self.sent:
            self.sent = True
            await self.world.routing.agent_message(
                from_conversation="dm-main", to_agent="cs", text="And yesterday?"
            )
            self.steps.append(reply(self.reply_text))
        return await super().complete(request, on_delta)


async def test_an_answer_returns_when_the_next_message_opens_a_turn_at_once(
    world: World,
) -> None:
    world.script(
        "main",
        reply("", ("tell_agent", {"agent": "cs", "message": "Any complaints today?"})),
        reply("Asked cs."),
    )
    world.noeta.models["cs"] = _SendDuringReply(world, "Quiet day, no complaints.")
    await world.routing.owner_message("ask cs how support is going", agent_id="main")
    await world.settle()

    answers = [
        d["text"]
        for d in await world.routing.deliveries("dm-main")
        if d["cause_kind"] == "agent_message"
    ]
    assert any("Quiet day, no complaints." in text for text in answers)
    assert len(answers) == 2  # the follow-up was answered too


async def test_a_conversation_begun_twice_at_once_is_one(world: World) -> None:
    # It is a matter of luck whether two of them meet.
    for n in range(60):
        begun = await asyncio.gather(
            *(world.routing.setup_conversation(f"bot:b{n}", "一起") for _ in range(8))
        )
        assert len({conversation["id"] for conversation in begun}) == 1
