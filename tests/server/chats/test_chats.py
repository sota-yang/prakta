# ruff: noqa: RUF001
"""What the owner sees of a Bot's chats with others: who is unhappy with an
answer, what people ask about, and how the owner steps in."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest
from noeta.testing import reply

import prakta_sdk as sdk
from prakta.agents import Agents
from prakta.chats import Chats
from prakta.memories import Memories
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches


class Judge:
    """The default model, asked outside any conversation."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.answers: list[Any] = []

    async def complete(self, system: str, text: str, **_: Any) -> str:
        self.asked.append(text)
        if not self.answers:
            raise LookupError("no model")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)


class Desk:
    def __init__(self, world: World) -> None:
        self.world = world
        self.judge = Judge()
        agents = Agents(world.db, world.host, data_dir=world.root / "data")
        self.memories = Memories(world.db, world.host, agents, world.routing, world.live)
        self.chats = Chats(
            world.db,
            world.live,
            world.routing,
            cast(Any, self.judge),
            world.asks,
            self.memories,
            world.usage,
            quiet=0,
        )
        self.count = 0

    async def says(self, text: str, who: str = "user1", answer: str = "好的。") -> None:
        """Someone writes in the group, the Bot answers, and the judge has had
        its turn."""
        self.count += 1
        self.world.models["cs"].add(reply(answer))
        await self.world.group_message(text, f"m{self.count}", sender=who)
        await self.world.settle()
        while self.chats._judging:
            await asyncio.sleep(0.01)

    async def overview(self) -> dict[str, Any]:
        found = await self.chats.overview("cs")
        assert_matches("getChats", 200, found)
        return found

    async def people(self, **more: Any) -> list[tuple[str, str, str]]:
        found = await self.chats.people("cs", **more)
        assert_matches("listChatPeople", 200, found)
        return [(p["who"], p["question"], p["state"]) for p in found["items"]]

    async def chat(self) -> str:
        [chat] = [c for c in await self.world.routing.conversations() if c["place_kind"] == "chat"]
        return str(chat["id"])


@pytest.fixture
async def desk(database_url: str, tmp_path: Path) -> AsyncIterator[Desk]:
    async with running_world(database_url, tmp_path) as world:
        await start_host(world)
        desk = Desk(world)
        await desk.memories.agents.initialize()
        yield desk
        await desk.chats.stop()


async def test_only_an_answer_someone_is_unhappy_with_needs_a_look(desk: Desk) -> None:
    await desk.says("怎么换密钥", answer="在后台的「账号」里改密码。")
    await desk.says("额度怎么算", who="user2")
    # Whoever writes once costs no model call.
    assert desk.judge.asked == []
    overview = await desk.overview()
    assert (overview["people"], overview["look"]) == (2, [])
    assert [(p["binding"]["agent_id"], p["today"]) for p in overview["places"]] == [("cs", 2)]

    desk.judge.answers = [{"missed": True, "why": "回了一句「不是这个意思」"}]
    await desk.says("不是这个意思，我说的是 API 密钥")
    [asked] = desk.judge.asked
    assert asked.index("怎么换密钥") < asked.index("Bot: 在后台") < asked.index("不是这个意思")
    assert asked.endswith("Judge by: @user1")
    [look] = (await desk.overview())["look"]
    assert (look["kind"], look["who"], look["question"]) == ("missed", "@user1", "怎么换密钥")
    assert look["why"] == "回了一句「不是这个意思」"
    assert await desk.people() == [
        ("@user1", "怎么换密钥", "missed"),
        ("@user2", "额度怎么算", "answered"),
    ]

    # Thanking for the next answer settles it by itself.
    desk.judge.answers = [{"missed": False, "why": ""}]
    await desk.says("好的谢谢")
    assert (await desk.overview())["look"] == []

    desk.judge.answers = ['Sure: {"missed": true, "why": "again"}', "nonsense", RuntimeError("x")]
    await desk.says("还是不行")
    [look] = (await desk.overview())["look"]
    await desk.chats.dismiss(int(look["id"]))
    assert (await desk.overview())["look"] == []
    with pytest.raises(KeyError):
        await desk.chats.dismiss(int(look["id"]))
    for text in ("嗯", "再说一次"):
        await desk.says(text)
    assert (await desk.overview())["look"] == []


async def test_what_people_ask_about(desk: Desk) -> None:
    for n in range(4):
        await desk.says(f"第 {n} 个问题 100%", who=f"user{n}")
    desk.judge.answers = [
        {
            "topics": [
                {"name": "额度", "numbers": [1, 2, 9]},
                {"name": "发票", "numbers": [3, "x"]},
                {"name": "", "numbers": [4]},
            ]
        }
    ]
    await desk.chats.sort_topics("cs")
    # The latest to write come first, so 1 and 2 are user3 and user2.
    assert (await desk.overview())["topics"] == [
        {"name": "额度", "count": 2},
        {"name": "发票", "count": 1},
    ]
    assert [who for who, _, _ in await desk.people(topic="额度")] == ["@user3", "@user2"]

    # Asked again only once somebody new wrote, with the names in use.
    desk.judge.answers = [{"topics": [{"name": "额度", "numbers": [1, 2, 3, 4, 5]}]}]
    await desk.says("第 4 个问题", who="user4")
    await desk.chats.sort_topics("cs")
    assert "Names in use: 发票, 额度" in desk.judge.asked[-1]
    calls = len(desk.judge.asked)
    await desk.chats.sort_topics("cs")
    await desk.chats.sort_topics("work")
    assert len(desk.judge.asked) == calls

    assert [who for who, _, _ in await desk.people(query="第 2 个")] == ["@user2"]
    assert await desk.people(query="_00%") == []
    assert len(await desk.people(query="100%")) == 4
    first = await desk.chats.people("cs", limit=3)
    rest = await desk.chats.people("cs", limit=3, cursor=first["next_cursor"])
    assert [len(first["items"]), len(rest["items"]), rest["next_cursor"]] == [3, 2, None]


async def test_the_owner_steps_in(desk: Desk) -> None:
    world = desk.world
    await desk.says("怎么换密钥", answer="在「账号」里改密码。")
    desk.judge.answers = [{"missed": True, "why": "不对"}]
    await desk.says("不对吧")
    chat = await desk.chat()
    sent = len(world.channel.sent)

    memory = await desk.chats.correct(
        chat,
        "在「密钥」里新建一个。",
        question="怎么换密钥",
        wrong="在「账号」里改密码。",
        send=True,
    )
    assert memory["type"] == "feedback" and memory["title"] == "在「密钥」里新建一个。"
    assert "怎么换密钥" in memory["text"] and "在「账号」里改密码。" in memory["text"]
    assert [m["file"] for m in (await desk.memories.list("cs"))["items"]] == [memory["file"]]
    [said] = world.channel.sent[sent:]
    assert (said.chat_id, said.text) == ("g1", "在「密钥」里新建一个。")
    assert (await desk.overview())["look"] == []

    # The Bot knows what was said in its name.
    await desk.says("好了，谢谢")
    seen = "\n".join(m.text for m in world.models["cs"].requests[-1].messages)
    assert "Your owner answered in this chat in your name" in seen

    sent = len(world.channel.sent)
    await desk.chats.correct(chat, "别的", send=False)
    assert len(world.channel.sent) == sent
    dm = (await world.routing.owner_dm("cs"))["id"]
    with pytest.raises(ValueError):
        await desk.chats.correct(dm, "x", send=False)
    with pytest.raises(ValueError):
        await desk.chats.say(chat, " ")


async def test_a_question_to_the_owner_needs_a_look(desk: Desk) -> None:
    ask = {"title": "查 502", "prompt": "user1 说一直报 502。"}
    desk.world.models["cs"].add(reply("", ("ask_for_task", ask)))
    await desk.says("一直报 502", answer="转给负责人了。")
    [look] = (await desk.overview())["look"]
    assert (look["kind"], look["session_id"]) == ("ask", await desk.chat())
    assert look["who"] == "relaydesk 用户群" and "查 502" in look["question"]
    assert [state for _, _, state in await desk.people()] == ["waiting"]


async def test_chatter_that_never_called_the_bot_is_no_question(desk: Desk) -> None:
    routing = desk.world.routing
    [binding] = await routing.list_bindings(agent_id="cs")
    await routing.update_binding(binding["id"], {"wake_mode": "at"})
    await desk.says("怎么退款")

    async def chatter(text: str, who: str) -> None:
        desk.count += 1
        await routing.inbound(
            sdk.InboundMessage(
                channel="bot",
                chat_id="g1",
                chat_kind="group",
                sender_id=f"u-{who}",
                sender_name=f"@{who}",
                text=text,
                message_id=f"m{desk.count}",
            )
        )
        while desk.chats._judging:
            await asyncio.sleep(0.01)

    await chatter("今天吃什么", "user9")
    assert desk.judge.asked == []
    # Right after an answer, its asker need not call the Bot to be unhappy.
    desk.judge.answers = [{"missed": True, "why": "说答得不对"}]
    await chatter("这答的什么", "user1")
    overview = await desk.overview()
    assert (overview["people"], overview["places"][0]["today"]) == (1, 1)
    assert [look["who"] for look in overview["look"]] == ["@user1"]
