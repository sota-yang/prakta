# ruff: noqa: RUF001
"""The main Bot sets up a Bot, a plugin or a skill: what a turn changed is
found by comparing, shown, and can be taken back."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from noeta.testing import reply

from prakta.routing import Cause
from tests.server.api.conftest import git
from tests.spec.contract import assert_matches

pytestmark = pytest.mark.asyncio

Act = Callable[[], Awaitable[Any]]


def does(world: dict[str, Any], *acts: Act) -> None:
    """The Bot's next model calls: each does its act, the last one for good."""
    model, left = world["model"], list(acts)
    model.steps.clear()

    async def complete(request: Any, on_delta: Any = None) -> Any:
        if not request.tools:
            return reply("名字")  # a side call, not the Bot's turn
        model.requests.append(request)
        await (left.pop(0) if len(left) > 1 else left[0])()
        return reply("好了。")

    model.complete = complete


async def turn(world: dict[str, Any], subject: str, act: Act, text: str = "") -> dict[str, Any]:
    """Send ``text``, have the Bot do ``act`` in its turn, and return the
    setup once the turn is over."""
    does(world, act)
    sent = await send(world, subject, text)
    assert_matches("sendSetupMessage", 200, sent)
    return await over(world, subject)


async def send(world: dict[str, Any], subject: str, text: str = "") -> dict[str, Any]:
    body = {"text": text} if text else {}
    sent = await world["http"].post(f"/api/setup/{subject}/messages", json=body)
    assert sent.status_code == 200, sent.text
    return sent.json()


async def over(world: dict[str, Any], subject: str) -> dict[str, Any]:
    http, container = world["http"], world["container"]
    async with asyncio.timeout(20):
        while True:
            async with container.db.transaction() as conn:
                cursor = await conn.execute("SELECT bool_or(running) FROM prakta.setup_threads")
                row = await cursor.fetchone()
            if row is not None and not row[0]:
                break
            await asyncio.sleep(0.02)
    got = await http.get(f"/api/setup/{subject}")
    assert_matches("getSetup", 200, got.json())
    return got.json()


async def undo(world: dict[str, Any], change: dict[str, Any]) -> httpx.Response:
    return await world["http"].post(f"/api/setup/changes/{change['id']}/undo")


async def said(world: dict[str, Any], setup: dict[str, Any]) -> list[str]:
    """How each message of the owner begins."""
    entries = (await world["http"].get(f"/api/sessions/{setup['session_id']}/entries")).json()
    return [e["text"][:2] for e in entries["items"] if e["speaker"]["kind"] == "owner"]


async def nothing() -> None:
    return None


def told(world: dict[str, Any]) -> str:
    """What the Bot got to read since it last spoke."""
    new = []
    for message in reversed(world["model"].requests[-1].messages):
        if message.role == "assistant":
            break
        new.append(message.text)
    return "\n".join(reversed(new))


async def test_a_bot_is_changed_and_the_change_taken_back(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    await http.post("/api/agents", json={"name": "评审", "id": "review", "persona": "旧的指令。"})
    before = await http.get("/api/setup/bot/review")
    assert_matches("getSetup", 200, before.json())
    assert before.json() == {"session_id": None, "changes": []}

    async def act() -> None:
        # As its own commands do it, and as a file written on the way.
        await http.patch("/api/agents/review", json={"persona": "新的指令。", "effort": "high"})
        await http.patch("/api/agents/review/plugins/demo_card", json={"actions": {"greet": "off"}})
        soul = container.agents.agent_dir("review") / "skills" / "tea" / "SKILL.md"
        soul.parent.mkdir(parents=True, exist_ok=True)
        soul.write_text("泡茶。\n")
        rule = {"agent_id": "review", "cron": "0 9 * * *", "message": "看一遍", "title": "早上"}
        assert (await http.post("/api/schedules", json=rule)).status_code == 201

    got = await turn(world, "bot/review", act, "话说短一点")
    assert "话说短一点" in told(world) and "旧的指令。" in told(world)
    [change] = got["changes"]
    fields = {f["title"]: (f["before"], f["after"].strip()) for f in change["fields"]}
    when = fields.pop("自动化「早上」")
    assert when[0] == "" and "看一遍" in when[1]
    assert fields == {
        "指令": ("旧的指令。", "新的指令。"),
        "推理强度": ("默认", "高"),
        "Demo Card Plugin：Greet": ("需确认", "禁用"),
        "技能「tea」": ("", "泡茶。"),
    }
    session = await http.get(f"/api/sessions/{got['session_id']}")
    assert session.json()["title"] == "评审"

    # Beside its page, and nowhere else.
    listed = (await http.get("/api/sessions")).json()["items"]
    assert got["session_id"] not in [s["id"] for s in listed]
    assert got["session_id"] not in (await http.get("/api/tree")).text
    assert (await http.get("/api/tasks")).json()["items"] == []

    undone = await http.post(f"/api/setup/changes/{change['id']}/undo")
    assert undone.status_code == 200, undone.text
    assert_matches("undoSetupChange", 200, undone.json())
    assert undone.json()["undone"] is True
    bot = (await http.get("/api/agents/review")).json()
    assert bot["soul"]["body_md"].strip() == "旧的指令。" and bot["effort"] == "medium"
    grants = container.plugins.grants
    assert grants.picked("review", "demo_card", "greet") is None
    assert await container.schedules.list_schedules(agent_id="review") == []
    assert not (container.agents.agent_dir("review") / "skills" / "tea" / "SKILL.md").exists()
    # Taking it back is no change of the next turn.
    assert len((await turn(world, "bot/review", nothing, "好"))["changes"]) == 1


async def test_what_was_changed_again_cannot_be_taken_back(world: dict[str, Any]) -> None:
    http = world["http"]

    async def rename() -> None:
        await http.patch("/api/agents/main", json={"name": "小助", "persona": "一。"})

    got = await turn(world, "bot/main", rename, "改名")
    await http.patch("/api/agents/main", json={"persona": "二。"})
    refused = await undo(world, got["changes"][0])
    assert refused.status_code == 409 and "指令" in refused.json()["error"]["message"]
    assert refused.json()["error"]["code"] == "changed_since"
    assert (await http.get("/api/agents/main")).json()["name"] == "小助"
    # What the owner changed between two turns is not the Bot's.
    assert len((await turn(world, "bot/main", nothing, "再看看"))["changes"]) == 1
    assert "二。" in told(world)
    # It knows by now how the Bot is.
    await turn(world, "bot/main", nothing, "谢谢")
    assert "二。" not in told(world)


async def test_a_plugin_is_set_up_without_a_word(world: dict[str, Any]) -> None:
    http = world["http"]

    async def act() -> None:
        settings = {"greeting": "你好"}
        done = await http.put("/api/plugins/demo_card/settings", json=settings)
        assert done.status_code == 200, done.text
        assert (await http.post("/api/plugins/demo_card/disable")).status_code == 200

    got = await turn(world, "plugin/demo_card", act)
    assert told(world).startswith("配置「Demo Card Plugin」") and "it works" in told(world)
    entries = (await http.get(f"/api/sessions/{got['session_id']}/entries")).json()["items"]
    assert entries[0]["text"] == "配置「Demo Card Plugin」"
    [change] = got["changes"]
    assert [(f["title"], f["before"], f["after"]) for f in change["fields"]] == [
        ("Greeting", "hi", "你好"),
        ("状态", "已启用", "未启用"),
    ]
    assert (await http.post(f"/api/setup/changes/{change['id']}/undo")).status_code == 200
    plugin = (await http.get("/api/plugins/demo_card")).json()
    assert plugin["enabled"] is True
    settings = (await http.get("/api/plugins/demo_card/settings")).json()
    assert settings["values"]["greeting"] == "hi"


async def test_a_skill_is_changed_and_put_back(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    skill = {"title": "refunds", "description": "How refunds work", "text": "Ask first."}
    assert (await http.post("/api/skills", json=skill)).status_code == 201
    folder = container.agents.data_dir / "skills" / "refunds"

    async def act() -> None:
        (folder / "SKILL.md").write_text("Never.\n")
        (folder / "table.md").write_text("| a |\n")

    got = await turn(world, "skill/shared:refunds", act, "改成从不退")
    assert str(folder) in told(world) and "Ask first." in told(world)
    [change] = got["changes"]
    assert [f["title"] for f in change["fields"]] == ["步骤", "table.md"]
    assert (await http.post(f"/api/setup/changes/{change['id']}/undo")).status_code == 200
    assert "Ask first." in (folder / "SKILL.md").read_text()
    assert not (folder / "table.md").exists()

    # One that comes with a plugin can be asked about.
    asked = await turn(world, "skill/plugin:demo_card:demo-guide", nothing, "这是什么")
    assert asked["changes"] == [] and "read-only" in told(world)


async def test_nothing_there_to_set_up(world: dict[str, Any]) -> None:
    http = world["http"]
    for subject in (
        "bot/nobody", "plugin/none", "skill/shared:none", "skill/x", "skill/shared:..",
        "skill/plugin:none:x", "person/ada",
    ):  # fmt: skip
        assert (await http.get(f"/api/setup/{subject}")).status_code == 404, subject
        sent = await http.post(f"/api/setup/{subject}/messages", json={"text": "x"})
        assert sent.status_code == 404, subject
    assert (await http.post("/api/setup/changes/none/undo")).status_code == 404


# -- what cannot simply be put back ------------------------------------------


async def test_a_key_is_taken_out_again_but_never_the_owners_own(world: dict[str, Any]) -> None:
    http, plugins = world["http"], world["container"].plugins

    def gives(value: str, **settings: str) -> Act:
        async def act() -> None:
            given = {"OPENAI_API_KEY": value, **settings}
            await http.put("/api/plugins/codex/settings", json=given)

        return act

    got = await turn(world, "plugin/codex", gives("sk-1"), "用这个 key")
    [change] = got["changes"]
    [field] = change["fields"]
    assert (field["before"], field["after"]) == ("未填写", "已填写")
    await gives("sk-own")()
    refused = await undo(world, change)
    assert refused.status_code == 409 and field["title"] in refused.json()["error"]["message"]
    assert await plugins.secret("codex", "OPENAI_API_KEY") == "sk-own"
    await gives("sk-1")()
    assert (await undo(world, change)).json()["undone"] is True
    assert await plugins.secret("codex", "OPENAI_API_KEY") == ""

    # Another key is a change to see; the one before is nowhere to be had.
    await gives("sk-2")()
    got = await turn(world, "plugin/codex", gives("sk-3"), "换一个")
    [field] = got["changes"][0]["fields"]
    assert (field["before"], field["after"]) == ("已填写", "已填写（已更改）")
    refused = await undo(world, got["changes"][0])
    assert refused.status_code == 409 and "没有保存" in refused.text
    assert refused.json()["error"]["code"] == "not_kept"
    assert await plugins.secret("codex", "OPENAI_API_KEY") == "sk-3"

    # What else there is goes back, and the card says what did not.
    got = await turn(world, "plugin/codex", gives("", model="gpt-x"), "删掉")
    undone = await undo(world, got["changes"][0])
    assert_matches("undoSetupChange", 200, undone.json())
    left = {f["title"]: f.get("not_restored", False) for f in undone.json()["fields"]}
    assert left.pop(field["title"]) is True and list(left.values()) == [False]
    settings = (await http.get("/api/plugins/codex/settings")).json()
    assert settings["values"]["model"] != "gpt-x"
    async with world["container"].db.transaction() as conn:
        cursor = await conn.execute(
            "SELECT state::text FROM prakta.setup_threads"
            " UNION ALL SELECT fields::text FROM prakta.setup_changes"
        )
        assert "sk-" not in str(await cursor.fetchall())


async def test_an_undo_that_fails_half_way_changes_nothing(world: dict[str, Any]) -> None:
    http = world["http"]
    rule = {"agent_id": "main", "event": "demo_card.greeted", "message": "回礼", "title": "问候"}
    made = (await http.post("/api/schedules", json=rule)).json()

    async def act() -> None:
        await http.patch("/api/agents/main", json={"name": "小助"})
        await http.delete(f"/api/schedules/{made['id']}")

    [change] = (await turn(world, "bot/main", act, "精简"))["changes"]
    await http.post("/api/plugins/demo_card/disable")
    refused = await undo(world, change)
    assert refused.status_code == 409 and "问候" in refused.json()["error"]["message"]
    assert (await http.get("/api/agents/main")).json()["name"] == "小助"
    await http.post("/api/plugins/demo_card/enable")
    assert (await undo(world, change)).status_code == 200
    assert (await http.get("/api/agents/main")).json()["name"] != "小助"
    rules = (await http.get("/api/schedules")).json()["items"]
    assert "demo_card.greeted" in [r["event"] for r in rules]


async def test_what_one_bot_took_from_another_goes_back_to_it(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    await http.post("/api/agents", json={"name": "评审", "id": "review", "persona": "评审。"})
    chat = {"channel": "demo", "chat_id": "c1", "chat_title": "大群", "agent_id": "main"}
    bound = await container.routing.create_binding({**chat, "group_note": "说中文"})
    rule = {"agent_id": "main", "cron": "0 9 * * *", "message": "看一遍", "title": "早上"}
    made = await container.schedules.create(rule)

    async def act() -> None:
        await container.routing.delete_binding(bound["id"])
        await container.routing.create_binding({**chat, "agent_id": "review", "wake_mode": "all"})
        await container.schedules.update(made["id"], {"agent_id": "review", "session_id": "s-1"})

    [change] = (await turn(world, "bot/review", act, "都交给它"))["changes"]
    assert {f["title"]: f["before"] for f in change["fields"]} == {
        "自动化「早上」": "由「主 Bot」执行",
        "渠道「大群」": "由「主 Bot」回复",
    }
    assert (await undo(world, change)).status_code == 200
    [binding] = await container.routing.list_bindings()
    assert (binding["agent_id"], binding["wake_mode"]) == ("main", "mention")
    assert binding["group_note"] == "说中文"
    schedules = {row["id"]: row for row in await container.schedules.list_schedules()}
    back = schedules[made["id"]]
    assert (back["agent_id"], back["session_id"]) == ("main", None)


async def test_files_come_back_as_they_were(world: dict[str, Any]) -> None:
    folder = world["container"].agents.data_dir / "skills" / "tea"
    (folder / "bin").mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(b"# Tea\r\nBoil.\r\n")
    (folder / "bin" / "run").write_text("#!/bin/sh\n")
    (folder / "bin" / "run").chmod(0o755)
    (folder / "cup.png").write_bytes(b"\x89PNG\0")

    async def act() -> None:
        (folder / "SKILL.md").write_text("# Tea\n")
        (folder / "bin" / "run").unlink()
        (folder / "cup.png").write_bytes(b"\x89PNG\0\0")
        (folder / "new").mkdir()
        (folder / "new" / "a.md").write_text("a")

    [change] = (await turn(world, "skill/shared:tea", act, "改"))["changes"]
    undone = (await undo(world, change)).json()
    assert [f["title"] for f in undone["fields"] if f.get("not_restored")] == ["cup.png"]
    assert (folder / "SKILL.md").read_bytes() == b"# Tea\r\nBoil.\r\n"
    assert (folder / "bin" / "run").stat().st_mode & 0o111
    assert not (folder / "new").exists()


@pytest.mark.parametrize("subject", ["skill/shared:tea", "bot/main"])
async def test_files_folders_and_links_change_places_and_back(
    world: dict[str, Any], subject: str
) -> None:
    agents = world["container"].agents
    home = agents.data_dir if subject.startswith("skill") else agents.agent_dir("main")
    folder = home / "skills" / "tea"
    (folder / "ref").mkdir(parents=True)
    (folder / "SKILL.md").write_text("# Tea\n")
    (folder / "ref" / "a.md").write_text("mine")
    (folder / "cup").write_text("a file")
    await agents.sync("main")
    own = world["tmp"] / "own"
    own.mkdir()
    (own / "a.md").write_text("the owner's")

    def files() -> dict[str, str]:
        found = sorted(folder.rglob("*"))
        return {f.name: f.read_text() for f in found if f.is_file() and not f.is_symlink()}

    async def act() -> None:
        (folder / "ref" / "a.md").unlink()
        (folder / "ref").rmdir()
        (folder / "ref").symlink_to(own)
        (folder / "cup").unlink()
        (folder / "cup").mkdir()
        (folder / "cup" / "b.md").write_text("in a folder")

    [change] = (await turn(world, subject, act, "改"))["changes"]
    undone = await undo(world, change)
    assert undone.status_code == 200, undone.text
    assert (own / "a.md").read_text() == "the owner's"
    assert not (folder / "ref").is_symlink()
    assert files() == {"SKILL.md": "# Tea\n", "a.md": "mine", "cup": "a file"}


@pytest.mark.parametrize("subject", ["skill/shared:tea", "bot/main"])
async def test_nothing_is_put_back_through_a_link(world: dict[str, Any], subject: str) -> None:
    agents = world["container"].agents
    home = agents.data_dir if subject.startswith("skill") else agents.agent_dir("main")
    folder = home / "skills" / "tea"
    (folder / "ref").mkdir(parents=True)
    (folder / "SKILL.md").write_text("# Tea\n")
    (folder / "ref" / "a.md").write_text("mine")
    (folder / "z.md").write_text("z")
    own = agents.data_dir / "own"
    own.mkdir()
    (own / "a.md").write_text("the owner's")

    async def act() -> None:
        (folder / "ref" / "a.md").unlink()
        (folder / "SKILL.md").write_text("# Coffee\n")

    [change] = (await turn(world, subject, act, "改"))["changes"]
    (folder / "ref").rmdir()
    (folder / "ref").symlink_to(own)
    refused = await undo(world, change)
    assert refused.status_code == 409 and "是一个链接" in refused.json()["error"]["message"]
    assert (own / "a.md").read_text() == "the owner's"
    assert (folder / "SKILL.md").read_text() == "# Coffee\n"

    (folder / "ref").unlink()
    (folder / "ref").mkdir()
    assert (await undo(world, change)).status_code == 200
    assert (folder / "ref" / "a.md").read_text() == "mine"


@pytest.mark.parametrize("subject", ["skill/shared:tea", "skill/main:tea"])
async def test_a_skill_that_is_a_link_is_changed_and_put_back(
    world: dict[str, Any], subject: str
) -> None:
    agents = world["container"].agents
    home = agents.data_dir if "shared" in subject else agents.agent_dir("main")
    folder = home / "skills" / "tea"
    own = world["tmp"] / "own"
    own.mkdir()
    (own / "SKILL.md").write_text("# Tea\n")
    folder.parent.mkdir(exist_ok=True)
    folder.symlink_to(own)

    async def act() -> None:
        (folder / "SKILL.md").write_text("# Coffee\n")
        (folder / "new").mkdir()
        (folder / "new" / "a.md").write_text("new")

    [change] = (await turn(world, subject, act, "改"))["changes"]
    undone = await undo(world, change)
    assert undone.status_code == 200, undone.text
    assert (own / "SKILL.md").read_text() == "# Tea\n"
    assert folder.is_symlink() and [f.name for f in own.iterdir()] == ["SKILL.md"]


@pytest.mark.parametrize(
    ("subject", "swapped"),
    [
        ("skill/shared:tea", "tea"),
        ("skill/shared:tea", ""),
        ("skill/main:tea", "tea"),
        ("bot/main", ""),
    ],
)
async def test_a_folder_a_turn_replaced_by_a_link_is_left_to_the_owner(
    world: dict[str, Any], subject: str, swapped: str
) -> None:
    agents = world["container"].agents
    home = agents.data_dir if "shared" in subject else agents.agent_dir("main")
    folder = home / "skills" / swapped
    file = "SKILL.md" if swapped else "tea/SKILL.md"
    own = world["tmp"] / "own"
    for place, text in ((folder, "# Tea\n"), (own, "the owner's")):
        (place / file).parent.mkdir(parents=True, exist_ok=True)
        (place / file).write_text(text)
        (place / file).with_name("ref").mkdir()
    (folder / file).with_name("ref").joinpath("a.md").write_text("a")

    async def act() -> None:
        shutil.rmtree(folder)
        folder.symlink_to(own)

    [change] = (await turn(world, subject, act, "换"))["changes"]
    refused = await undo(world, change)
    assert refused.status_code == 409 and "链接" in refused.json()["error"]["message"]
    assert (own / file).read_text() == "the owner's" and folder.is_symlink()
    assert (own / file).with_name("ref").is_dir()


@pytest.mark.parametrize("subject", ["skill/shared:tea", "skill/main:tea"])
async def test_a_deleted_skill_comes_back(world: dict[str, Any], subject: str) -> None:
    agents = world["container"].agents
    home = agents.data_dir if "shared" in subject else agents.agent_dir("main")
    folder = home / "skills" / "tea"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("# Tea\n")

    async def act() -> None:
        shutil.rmtree(folder)

    does(world, act)
    await send(world, subject, "删掉")
    async with asyncio.timeout(20):
        # It has no page any more, only its change is left.
        change = None
        while change is None:
            await asyncio.sleep(0.02)
            async with world["container"].db.transaction() as conn:
                cursor = await conn.execute("SELECT id FROM prakta.setup_changes")
                change = await cursor.fetchone()
    assert not folder.exists()
    assert (await undo(world, {"id": change[0]})).status_code == 200
    assert (folder / "SKILL.md").read_text() == "# Tea\n"


async def test_a_chat_rule_named_anew_gets_its_old_name_back(world: dict[str, Any]) -> None:
    routing = world["container"].routing
    rule = {"channel": "demo", "match": "大群", "match_type": "allowlist_dms", "agent_id": "main"}
    made = await routing.create_binding(rule)

    async def act() -> None:
        await routing.update_binding(made["id"], {"match": "小群"})

    [change] = (await turn(world, "bot/main", act, "改名"))["changes"]
    undone = await undo(world, change)
    assert undone.status_code == 200, undone.text
    assert [b["match"] for b in await routing.list_bindings()] == ["大群"]


async def test_only_what_is_the_bots_own_is_its_change(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    await http.post("/api/agents", json={"name": "评审", "id": "review", "persona": "评审。"})
    rule = {"agent_id": "main", "cron": "0 9 * * *", "message": "吃药", "title": "吃药"}
    chat = {"channel": "demo", "chat_id": "c1", "agent_id": "main"}

    async def act() -> None:
        # Elsewhere, meanwhile.
        await container.schedules.create(rule)
        await container.routing.create_binding(chat)

    assert (await turn(world, "bot/review", act, "你好"))["changes"] == []
    assert "吃药" not in told(world)
    await turn(world, "bot/review", nothing, "好")
    assert "This is about" not in told(world)


async def test_turning_a_plugin_on_and_off_keeps_what_was_forbidden(world: dict[str, Any]) -> None:
    http, grants = world["http"], world["container"].plugins.grants
    off = {"on": False, "actions": {"greet": "off"}}
    await http.patch("/api/agents/main/plugins/demo_card", json=off)
    await http.post("/api/plugins/demo_card/disable")

    async def act() -> None:
        await http.post("/api/plugins/demo_card/enable")

    for subject, titles in (("plugin/demo_card", ["状态"]), ("bot/main", [])):
        changes = (await turn(world, subject, act, "启用"))["changes"]
        assert [f["title"] for c in changes for f in c["fields"]] == titles
        for change in changes:
            assert (await undo(world, change)).status_code == 200
        assert not grants.uses("main", "demo_card")
        assert grants.picked("main", "demo_card", "greet") == "off"

    # And what a turn did choose for one that is off is taken back.
    await http.post("/api/plugins/demo_card/disable")

    async def allow() -> None:
        actions = {"on": True, "actions": {"greet": "allow"}}
        await world["container"].plugins.set_bot_plugin("main", "demo_card", **actions)

    [change] = (await turn(world, "bot/main", allow, "允许"))["changes"]
    assert [f["after"] for f in change["fields"]] == ["自动执行", "启用"]
    assert (await undo(world, change)).status_code == 200
    assert not grants.uses("main", "demo_card")
    assert grants.picked("main", "demo_card", "greet") == "off"


async def test_a_bots_own_skill_files_go_and_come_back(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = world["container"].agents
    skills = agents.agent_dir("main") / "skills"
    origin = world["tmp"] / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "SKILL.md").write_text("泡茶。\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "tea")

    async def act() -> None:
        skills.mkdir(exist_ok=True)
        git(skills, "clone", "-q", str(origin), "tea")
        (skills / "stray.md").write_text("x")
        (skills / "mine").mkdir()
        (skills / "mine" / "SKILL.md").write_text("m")

    [change] = (await turn(world, "bot/main", act, "装上"))["changes"]
    assert len(change["fields"]) == 3
    write_files = agents.write_files

    async def refuses(changes: dict[str, Any], **kwargs: Any) -> Any:
        if any("stray" in path for path in changes):
            raise RuntimeError("git is locked")
        return await write_files(changes, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(agents, "write_files", refuses)
        assert (await undo(world, change)).status_code == 409
    assert (skills / "tea" / "SKILL.md").read_text() == "泡茶。\n"
    assert (skills / "mine" / "SKILL.md").is_file() and (skills / "stray.md").is_file()
    undone = await undo(world, change)
    assert undone.status_code == 200, undone.text
    assert list(skills.iterdir()) == []


async def test_a_cloned_skill_goes_and_comes_back_with_its_history(world: dict[str, Any]) -> None:
    http, agents = world["http"], world["container"].agents
    skills = agents.agent_dir("main") / "skills"
    origin = world["tmp"] / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "SKILL.md").write_text("泡茶。\n")
    (origin / "README.md").symlink_to("SKILL.md")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "tea")
    rule = {"agent_id": "main", "event": "demo_card.greeted", "message": "回礼", "title": "问候"}
    made = (await http.post("/api/schedules", json=rule)).json()

    async def install() -> None:
        skills.mkdir(exist_ok=True)
        git(skills, "clone", "-q", str(origin), "tea")
        await http.delete(f"/api/schedules/{made['id']}")

    async def edit() -> None:
        (skills / "tea" / "SKILL.md").unlink()
        (skills / "tea" / "TEA.md").write_text("泡乌龙。\n")

    [installed] = (await turn(world, "bot/main", install, "装上"))["changes"]
    edited = (await turn(world, "bot/main", edit, "改"))["changes"][0]
    assert (await undo(world, edited)).status_code == 200
    assert [f.name for f in sorted(skills.glob("tea/*.md"))] == ["README.md", "SKILL.md"]
    assert git(skills / "tea", "status", "--porcelain") == ""

    # The event is gone for now: nothing goes back, and the clone stays whole.
    await http.post("/api/plugins/demo_card/disable")
    refused = await undo(world, installed)
    assert refused.json()["error"]["code"] == "refused", refused.text
    assert (skills / "tea" / "README.md").read_text() == "泡茶。\n"
    assert git(skills / "tea", "status", "--porcelain") == ""
    await http.post("/api/plugins/demo_card/enable")
    assert (await undo(world, installed)).status_code == 200
    assert not (skills / "tea").exists()


async def test_the_only_file_of_a_cloned_skill_is_named_back(world: dict[str, Any]) -> None:
    folder = world["container"].agents.data_dir / "skills" / "tea"
    folder.mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    (folder / "SKILL.md").write_text("泡茶。\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "tea")

    async def rename() -> None:
        (folder / "SKILL.md").rename(folder / "A.md")

    [change] = (await turn(world, "skill/shared:tea", rename, "改名"))["changes"]
    assert (await undo(world, change)).status_code == 200
    assert git(folder, "status", "--porcelain") == ""


async def test_a_plugin_with_a_broken_manifest_is_in_nobodys_way(world: dict[str, Any]) -> None:
    http, plugins = world["http"], world["container"].plugins
    file = world["container"].agents.data_dir / "plugins/notes/.noeta-plugin/plugin.json"
    file.parent.mkdir(parents=True)
    sound: dict[str, Any] = {
        "name": "notes",
        "title": "笔记",
        "settings": [{"key": "book", "title": "本子", "type": "string"}],
        "secrets": [{"key": "TOKEN", "title": "口令"}],
        "actions": [{"name": "save", "title": "保存"}],
    }
    broken = {
        **sound,
        "settings": [{"key": "book", "type": "choice", "options": ["a"]}, {"title": "空"}],
        "actions": [{"name": "save"}, "load", {"title": "删除"}],
    }
    file.write_text(json.dumps(broken))
    await plugins.sync_installs()
    filled = await http.put("/api/plugins/notes/settings", json={"TOKEN": "t-1"})
    assert filled.status_code == 200, filled.text

    async def rename() -> None:
        await http.patch("/api/agents/main", json={"name": "小助"})

    [change] = (await turn(world, "bot/main", rename, "改名"))["changes"]
    assert [f["title"] for f in change["fields"]] == ["名称"]

    async def repair() -> None:
        file.write_text(json.dumps(sound))
        await plugins.reread("notes")
        await http.post("/api/plugins/notes/enable")

    [change] = (await turn(world, "plugin/notes", repair, "修好"))["changes"]
    shown = {f["title"]: (f["before"], f["after"]) for f in change["fields"]}
    assert shown["状态"] == ("未启用", "已启用") and "口令" not in shown
    assert (await undo(world, change)).status_code == 200
    assert await plugins.secret("notes", "TOKEN") == "t-1"


# -- turns that overlap ---------------------------------------------------------


async def test_a_message_during_a_turn_loses_no_change(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    began, go = asyncio.Event(), asyncio.Event()

    async def first() -> None:
        await http.patch("/api/agents/main", json={"description": "一"})
        began.set()
        await go.wait()

    async def second() -> None:
        await http.patch("/api/agents/main", json={"effort": "low"})

    does(world, first, second, nothing)
    await send(world, "bot/main", "先改描述")
    async with asyncio.timeout(20):
        await began.wait()
        await send(world, "bot/main", "再改强度")
        go.set()
        titles: list[str] = []
        while len(titles) < 2:
            got = await over(world, "bot/main")
            titles = [f["title"] for c in got["changes"] for f in c["fields"]]
            await asyncio.sleep(0.02)
    assert sorted(titles) == ["推理强度", "简介"]
    assert (await container.agents.get_agent("main")).effort == "low"


async def test_a_click_without_words_starts_nothing_while_the_bot_is_at_it(
    world: dict[str, Any],
) -> None:
    began, go = asyncio.Event(), asyncio.Event()

    async def wait() -> None:
        began.set()
        await go.wait()

    does(world, wait, nothing)
    await send(world, "plugin/demo_card")
    async with asyncio.timeout(20):
        await began.wait()
        again = await send(world, "plugin/demo_card")
        go.set()
    await over(world, "plugin/demo_card")
    assert await said(world, again) == ["配置"]


async def test_a_click_without_words_waits_for_an_open_question(world: dict[str, Any]) -> None:
    setup = await turn(world, "plugin/demo_card", nothing)
    ask = await world["container"].asks.ask_owner(
        task_id=setup["session_id"],
        root_id=setup["session_id"],
        call_id="c1",
        question="用哪个账号",
        options=[{"label": "公司"}, {"label": "个人"}],
    )
    await send(world, "plugin/demo_card")
    assert await said(world, setup) == ["配置"]
    await world["container"].asks.expire(ask["id"])
    await turn(world, "plugin/demo_card", nothing)
    assert await said(world, setup) == ["配置", "配置"]


async def test_a_message_that_is_slow_to_go_in_loses_no_change(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    host = world["container"].noeta_host
    put_in = host.send

    async def late(*args: Any, **kwargs: Any) -> int:
        # The new conversation is waiting for its first message by now.
        await asyncio.sleep(0.3)
        return await put_in(*args, **kwargs)

    monkeypatch.setattr(host, "send", late)

    async def act() -> None:
        await world["http"].patch("/api/agents/main", json={"effort": "low"})

    [change] = (await turn(world, "bot/main", act, "省一点"))["changes"]
    assert [f["title"] for f in change["fields"]] == ["推理强度"]


async def test_two_clicks_at_once_start_one_turn(world: dict[str, Any]) -> None:
    began, go = asyncio.Event(), asyncio.Event()

    async def wait() -> None:
        began.set()
        await go.wait()

    does(world, wait, nothing)
    first, _ = await asyncio.gather(*(send(world, "plugin/demo_card") for _ in range(2)))
    async with asyncio.timeout(20):
        await began.wait()
        go.set()
    await over(world, "plugin/demo_card")
    assert await said(world, first) == ["配置"]


async def test_an_answer_or_a_report_begins_a_turn_too(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    session = (await turn(world, "bot/main", nothing, "你好"))["session_id"]
    for n, kind in enumerate(("ask_answer", "worker_session"), 1):
        # By hand in between: not what the Bot did.
        await http.patch("/api/agents/main", json={"color": f"#00000{n}"})

        async def act(n: int = n) -> None:
            await http.patch("/api/agents/main", json={"description": f"第 {n} 次"})

        does(world, act)
        await container.routing.deliver(session, "好了", Cause(kind, ref=f"x{n}"))
        async with asyncio.timeout(20):
            while len(got := (await over(world, "bot/main"))["changes"]) < n:
                await asyncio.sleep(0.02)
        assert [f["title"] for f in got[0]["fields"]] == ["简介"]


async def test_an_undo_meanwhile_is_not_what_the_turn_changed(world: dict[str, Any]) -> None:
    http = world["http"]

    async def rename() -> None:
        await http.patch("/api/agents/main", json={"name": "小助"})

    async def deny() -> None:
        await http.patch("/api/agents/main/plugins/demo_card", json={"actions": {"greet": "off"}})

    [renamed] = (await turn(world, "bot/main", rename, "改名"))["changes"]
    [denied] = (await turn(world, "plugin/demo_card", deny, "主 Bot 不许用"))["changes"]

    async def act() -> None:
        await http.patch("/api/agents/main", json={"description": "新的"})
        for change in (renamed, denied):
            assert (await undo(world, change)).status_code == 200

    got = await turn(world, "bot/main", act, "写个描述")
    assert [f["title"] for f in got["changes"][0]["fields"]] == ["简介"]
    assert [c["undone"] for c in got["changes"]] == [False, True]


async def test_what_a_turn_changes_during_an_undo_elsewhere_stays_its_own(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, plugins = world["http"], world["container"].plugins

    async def deny() -> None:
        await http.patch("/api/agents/main/plugins/demo_card", json={"actions": {"greet": "off"}})

    [denied] = (await turn(world, "plugin/demo_card", deny, "主 Bot 不许用"))["changes"]
    grant = plugins.set_bot_plugin

    async def meanwhile(*args: Any, **kwargs: Any) -> Any:
        await http.patch("/api/agents/main", json={"description": "新的"})
        return await grant(*args, **kwargs)

    async def act() -> None:
        with monkeypatch.context() as patched:
            patched.setattr(plugins, "set_bot_plugin", meanwhile)
            assert (await undo(world, denied)).status_code == 200

    [change] = (await turn(world, "bot/main", act, "写个简介"))["changes"]
    assert [f["title"] for f in change["fields"]] == ["简介"]


async def test_a_message_that_does_not_go_in_ends_no_other_turn(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, setup = world["http"], world["container"].setup

    async def act() -> None:
        await http.patch("/api/agents/main", json={"description": "一"})
        with monkeypatch.context() as patched:
            patched.setattr(setup.routing, "owner_message", lambda *a, **k: 1 / 0)
            with pytest.raises(ZeroDivisionError):
                await setup.send("bot", "main", "再来")
        await http.patch("/api/agents/main", json={"effort": "low"})

    [change] = (await turn(world, "bot/main", act, "改"))["changes"]
    assert sorted(f["title"] for f in change["fields"]) == ["推理强度", "简介"]


async def test_its_conversation_is_not_sent_to_the_lists(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    live, sent = world["container"].live, list[tuple[str, Any]]()
    publish = live.publish_now

    async def watched(topic: str, op: str, data: Any) -> None:
        sent.append((topic, data))
        await publish(topic, op, data)

    monkeypatch.setattr(live, "publish_now", watched)
    session = (await turn(world, "bot/main", nothing, "你好"))["session_id"]
    async with asyncio.timeout(20):
        while not any(topic == f"session:{session}" for topic, _ in sent):
            await asyncio.sleep(0.02)
    assert session not in str([data for topic, data in sent if topic == "sessions"])
    _, snapshot = await live.snapshot("sessions")
    assert session not in str(snapshot)
