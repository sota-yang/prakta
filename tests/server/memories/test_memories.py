"""What Bots remember: read from their files, corrected with the index line in
step, and which conversations used it."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from noeta.testing import reply

from prakta.agents import Agents
from prakta.memories import Memories
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches

DAY = 86_400


def memory_text(name: str, about: str, body: str, **metadata: str) -> str:
    fields = "".join(f"  {k}: {v}\n" for k, v in {"type": "user", **metadata}.items())
    return f"---\nname: {name}\ndescription: {about}\nmetadata:\n{fields}---\n\n{body}\n"


class Kept:
    """The memories block over the world's conversations and real files."""

    def __init__(self, world: World) -> None:
        self.world = world
        data = world.root / "data"
        self.agents = Agents(world.db, world.host, data_dir=data)
        self.memories = Memories(world.db, world.host, self.agents, world.routing, world.live)

    def folder(self, bot: str) -> Path:
        return self.agents.agent_dir(bot) / "memory"

    def put(self, bot: str, name: str, text: str, *, line: str = "", days_old: int = 0) -> Path:
        path = self.folder(bot) / f"{name}.md"
        path.write_text(text, encoding="utf-8")
        if days_old:
            then = time.time() - days_old * DAY
            os.utime(path, (then, then))
        if line:
            with (self.folder(bot) / "MEMORY.md").open("a", encoding="utf-8") as index:
                index.write(f"- [{line}]({name}.md) — {name}\n")
        return path

    def index(self, bot: str) -> str:
        return (self.folder(bot) / "MEMORY.md").read_text(encoding="utf-8")

    async def items(self, bot: str, query: str = "") -> dict[str, dict[str, Any]]:
        found = await self.memories.list(bot, query=query)
        assert_matches("listMemories", 200, found)
        return {item["file"]: item for item in found["items"]}


@pytest.fixture
async def kept(database_url: str, tmp_path: Path) -> AsyncIterator[Kept]:
    async with running_world(database_url, tmp_path) as world:
        await start_host(world)
        kept = Kept(world)
        await kept.agents.initialize()
        yield kept


async def until(check: Callable[[], Awaitable[Any]]) -> Any:
    for _ in range(200):
        found = await check()
        if found:
            return found
        await asyncio.sleep(0.02)
    raise AssertionError("it did not happen")


async def test_what_the_page_shows_of_each_memory(kept: Kept) -> None:
    kept.put("cs", "tea", memory_text("tea", "爱喝茶", "只喝绿茶。", folder="习惯"), line="喝什么")
    kept.put("cs", "coffee", memory_text("coffee", "爱喝咖啡", "每天两杯。", contradicts="tea"))
    kept.put("cs", "bare", "下午不开会\n", days_old=200)
    kept.put("cs", "slip", memory_text("slip", "deploy: only on Fridays", "x", folder="上线"))
    (kept.folder("cs") / "note.txt").write_text("no memory")

    items = await kept.items("cs")
    assert set(items) == {"tea.md", "coffee.md", "bare.md", "slip.md"}
    tea, coffee, bare, slip = (items[f"{n}.md"] for n in ("tea", "coffee", "bare", "slip"))
    assert (tea["title"], tea["about"], tea["folder"]) == ("喝什么", "爱喝茶", "习惯")
    assert (coffee["title"], coffee["folder"]) == ("爱喝咖啡", None)
    assert (tea["contradicts"], coffee["contradicts"]) == (["coffee.md"], ["tea.md"])
    assert (bare["title"], bare["unused"], tea["unused"]) == ("bare", True, False)
    # The description's colon breaks the frontmatter; what it says still shows.
    assert (slip["about"], slip["folder"]) == ("deploy: only on Fridays", "上线")

    found = await kept.items("cs", "绿茶")
    assert [(f, i["match"]) for f, i in found.items()] == [("tea.md", "只喝绿茶。")]
    assert set(await kept.items("cs", "爱喝 每天")) == {"coffee.md"}
    assert await kept.items("cs", "没有这个词") == {}
    with pytest.raises(KeyError):
        await kept.memories.list("nobody")


async def test_the_owner_writes_corrects_and_forgets(kept: Kept) -> None:
    kept.put("cs", "tea", memory_text("tea", "爱喝茶", "只喝绿茶。", owner="x"), line="喝什么")
    made = await kept.memories.create("cs", "周五下午不发版。\n有事等周一。", folder="上线")
    assert_matches("getMemory", 200, made)
    assert (made["title"], made["folder"], made["type"]) == ("周五下午不发版。", "上线", "user")
    assert f"- [周五下午不发版。]({made['file']})\n" in kept.index("cs")
    twin = await kept.memories.create("cs", "周五下午不发版。")
    assert twin["file"] != made["file"]

    fixed = await kept.memories.update("cs", "tea.md", text="只喝红茶。", folder="习惯")
    assert (fixed["title"], fixed["about"], fixed["text"]) == ("喝什么", "只喝红茶。", "只喝红茶。")
    # What the Bot has in front of it in every conversation says the new fact.
    assert "- [喝什么](tea.md) — 只喝红茶。\n" in kept.index("cs")
    raw = (kept.folder("cs") / "tea.md").read_text()
    assert "爱喝茶" not in raw and "owner: x" in raw and "folder: 习惯" in raw
    [commit, *_] = await kept.agents.history("agents/cs/memory/tea.md")
    assert set(commit.files) == {"agents/cs/memory/tea.md", "agents/cs/memory/MEMORY.md"}
    assert commit.author == "owner"
    renamed = await kept.memories.update("cs", "tea.md", title="茶", folder="")
    assert (renamed["title"], renamed["folder"], renamed["text"]) == ("茶", None, "只喝红茶。")

    assert await kept.memories.forget("cs", ["tea.md", "gone.md"]) == 1
    assert "tea.md" not in kept.index("cs") and made["file"] in kept.index("cs")
    with pytest.raises(KeyError):
        await kept.memories.get("cs", "tea.md")
    for wrong in ("MEMORY.md", "../SOUL.md"):
        with pytest.raises(KeyError):
            await kept.memories.update("cs", wrong, text="x")
    with pytest.raises(ValueError):
        await kept.memories.create("cs", "  ")


async def test_keeping_one_of_two_that_contradict(kept: Kept) -> None:
    kept.put("cs", "tea", memory_text("tea", "爱喝茶", "茶"), line="茶")
    kept.put(
        "cs", "coffee", memory_text("coffee", "爱喝咖啡", "咖啡", contradicts="tea"), line="啡"
    )
    with pytest.raises(ValueError):
        made = await kept.memories.create("cs", "别的")
        await kept.memories.keep("cs", made["file"])
    settled = await kept.memories.keep("cs", "coffee.md")
    assert (settled["contradicts"], settled["text"]) == ([], "咖啡")
    assert "tea.md" not in await kept.items("cs")
    assert "contradicts" not in (kept.folder("cs") / "coffee.md").read_text()


async def test_what_a_conversation_used_and_wrote(kept: Kept) -> None:
    world, memories = kept.world, kept.memories
    tea = kept.put("cs", "tea", memory_text("tea", "爱喝茶", "绿茶"), line="茶", days_old=200)
    elsewhere = kept.put("main", "tea", memory_text("tea", "别人的", "x"))
    new = kept.folder("cs") / "cup.md"
    steps = [
        reply("", ("Read", {"file_path": str(tea)})),
        reply("", ("Read", {"file_path": str(elsewhere)})),
        reply("", ("Write", {"file_path": str(new), "content": memory_text("cup", "杯子", "大")})),
        reply("好"),
    ]
    world.models["cs"].add(*steps)
    task = await world.tasks.open("泡茶", agent_id="cs", title="泡茶")
    await world.settle()

    async def noted() -> Any:
        found = await memories.of_session(task["id"])
        return found if len(found) == 2 else None

    found = await until(noted)
    assert_matches("listSessionMemories", 200, {"items": found})
    assert {(m["file"], m["used"], m["written"]) for m in found} == {
        ("tea.md", True, False),
        ("cup.md", False, True),
    }
    items = await kept.items("cs")
    assert items["tea.md"]["last_used_at"] and not items["tea.md"]["unused"]
    assert items["cup.md"]["last_used_at"] is None
    [use] = (await memories.get("cs", "tea.md"))["uses"]
    assert (use["session_id"], use["how"]) == (task["id"], "used")

    # A job reads every memory to tidy them, which makes none of them needed.
    world.models["main"].add(reply("", ("Read", {"file_path": str(elsewhere)})), reply("好"))
    job = await world.routing.job_conversation("main", "schedule-tidy")
    await world.routing.deliver_scheduled(schedule_id="tidy", agent_id="main", text="整理")
    await world.settle()
    await world.host._hooks.drain()
    assert await memories.of_session(job["id"]) == []
    assert (await kept.items("main"))["tea.md"]["last_used_at"] is None

    await memories.forget("cs", ["tea.md"])
    assert [m["file"] for m in await memories.of_session(task["id"])] == ["cup.md"]


async def test_a_bot_is_told_about_folders(kept: Kept) -> None:
    await kept.world.tasks.open("你好", agent_id="cs", title="你好")
    await kept.world.settle()
    [request, *_] = kept.world.models["cs"].requests
    system = "\n".join(part.text for part in request.system)
    assert "Give each memory a `folder` under `metadata`" in system
    assert f"stays directly in `{kept.folder('cs')}" in system


async def test_a_model_picks_the_memories_once_the_index_overflows(kept: Kept) -> None:
    world = kept.world
    index = "".join(f"- [第 {n} 条](m{n}.md) — {n}\n" for n in range(210))
    for n in range(210):
        kept.put("cs", f"m{n}", memory_text(f"m{n}", f"第 {n} 条", f"事实 {n}"))
    assert not next(s for s in await kept.agents.specs() if s.id == "cs").recall
    await kept.agents.write_files({"agents/cs/memory/MEMORY.md": index}, message="Many")
    assert {s.id for s in await kept.agents.specs() if s.recall} == {"cs"}

    world.models["cs"].add(reply('{"selected_memories": ["m207.md"]}'), reply("记得"))
    task = await world.tasks.open("第 207 条是什么", agent_id="cs", title="问")
    await world.settle()
    assert "事实 207" in str(world.models["cs"].requests[-1].messages)
    [used] = await until(lambda: kept.memories.of_session(task["id"]))
    assert (used["file"], used["used"]) == ("m207.md", True)

    # A Bot with this many still opens its page and finds one at once.
    started = time.monotonic()
    assert len(await kept.items("cs")) == 210
    assert set(await kept.items("cs", "事实 207")) == {"m207.md"}
    assert time.monotonic() - started < 1

    await kept.agents.write_files({"agents/cs/memory/MEMORY.md": "- one\n"}, message="Few")
    asked = len(world.models["cs"].requests)
    await world.routing.owner_message("再说一次", conversation_id=task["id"])
    await world.settle()
    assert len(world.models["cs"].requests) == asked + 1
