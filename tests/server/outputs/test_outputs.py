# ruff: noqa: RUF001
"""Outputs of real conversations: versions, whose they are, what comments
become, and what a signed path does and does not serve."""

from __future__ import annotations

import io
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar, cast

import pytest
from noeta.testing import reply

from prakta.outputs import MAX_BYTES, OutputConflict, OutputTooLarge
from prakta_sdk import OpenedFile
from tests.server.session_world import World, running_world, start_host
from tests.spec.contract import assert_matches


@pytest.fixture
async def world(database_url: str, tmp_path: Path) -> AsyncIterator[World]:
    async with running_world(database_url, tmp_path) as world:
        await start_host(world)
        await world.sessions.start()
        yield world


async def data(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def packed(**files: bytes) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name.replace("__", "/").replace("_", "."))
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return out.getvalue()


async def task(world: World, bot: str = "cs") -> str:
    made = await world.tasks.open("写一份比较", agent_id=bot, title="比较")
    await world.settle()
    return str(made["id"])


def read(world: World, url: str) -> bytes | None:
    """What a url of ours serves, as the route asks for it."""
    token, output_id, version, path = url.removeprefix("/files/").split("/", 3)
    served = world.outputs.serve(token, output_id, version, path)
    return served.path.read_bytes() if served else None


async def test_versions_and_where_they_show(world: World) -> None:
    task_id = await task(world)
    made = await world.outputs.add(task_id, "report.md", data(b"# one", b"\n"), title="价格比较")
    assert_matches("addOutput", 201, made)
    assert (made["kind"], made["version"], made["size"]) == ("text", 1, 6)
    assert made["made_by"] == {"kind": "agent", "id": "cs"}
    again = await world.outputs.add(task_id, "report2.md", data(b"# two"), replaces=made["id"])
    assert (again["id"], again["title"], again["version"]) == (made["id"], "价格比较", 2)

    detail = await world.outputs.get(made["id"])
    assert_matches("getOutput", 200, detail)
    assert [read(world, v["url"]) for v in detail["versions"]] == [b"# two", b"# one\n"]
    assert_matches("listOutputs", 200, {"items": await world.outputs.of_session(task_id)})
    [brief] = (await world.tasks.get(task_id))["outputs"]
    assert (brief["title"], brief["version"]) == ("价格比较", 2)
    page = await world.sessions.entry_page(task_id)
    assert_matches("listSessionEntries", 200, page)
    shown = [(e["speaker"]["id"], e["output"]["version"]) for e in page["items"] if "output" in e]
    assert shown == [("cs", 1), ("cs", 2)]


@pytest.mark.parametrize(
    ("name", "content", "kind", "title"),
    [
        ("a.html", b"<p>x", "page", "a"),
        ("b.PNG", b"\x89PNG", "image", "b"),
        ("deck.pptx", b"PK\x00\x01", "file", "deck"),
        ("notes", "写".encode(), "text", "notes"),
        ("old.txt", "写好了".encode("gbk"), "file", "old"),
        ("big.log", b"x" * (1024 * 1024 + 1), "file", "big.log"),
        ("../../etc/x.md", b"x", "text", "x"),
    ],
)
async def test_kinds(world: World, name: str, content: bytes, kind: str, title: str) -> None:
    await world.routing.owner_dm("cs")
    made = await world.outputs.add("dm-cs", name, data(content))
    assert (made["kind"], made["title"]) == (kind, title)


async def test_a_page_with_its_files(world: World) -> None:
    await world.routing.owner_dm("cs")
    site = packed(index_html=b"<img src=img/a.png>", img__a_png=b"png")
    made = await world.outputs.add("dm-cs", "site", data(site), folder=True)
    [version] = (await world.outputs.get(made["id"]))["versions"]
    assert (made["kind"], version["folder"], version["url"][-16:]) == (
        "page",
        True,
        "files/index.html",
    )
    assert read(world, version["url"].replace("index.html", "img/a.png")) == b"png"
    archive, name = await world.outputs.download(made["id"])
    assert (name, archive.read_bytes()[:2]) == ("site.zip", b"PK")

    with pytest.raises(ValueError, match="needs an index"):
        await world.outputs.add("dm-cs", "x", data(packed(a_md=b"x")), folder=True)
    with pytest.raises(ValueError, match="unpacked"):
        await world.outputs.add("dm-cs", "x", data(b"no tar"), folder=True)
    link = io.BytesIO()
    with tarfile.open(fileobj=link, mode="w") as tar:
        info = tarfile.TarInfo("index.html")
        info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(ValueError, match="plain file"):
        await world.outputs.add("dm-cs", "x", data(link.getvalue()), folder=True)
    with pytest.raises((ValueError, tarfile.TarError)):
        await world.outputs.add("dm-cs", "x", data(packed(______out_html=b"x")), folder=True)
    assert len(await world.outputs.of_session("dm-cs")) == 1


async def test_what_is_refused_leaves_nothing_behind(world: World) -> None:
    await world.routing.owner_dm("cs")
    half = b"x" * (MAX_BYTES // 2)
    with pytest.raises(OutputTooLarge):
        await world.outputs.add("dm-cs", "a.bin", data(half, half, b"x"))
    for session, replaces in (("nowhere", ""), ("dm-cs", "o-none")):
        with pytest.raises(KeyError):
            await world.outputs.add(session, "a.md", data(b"x"), replaces=replaces)
    with pytest.raises(ValueError, match="name"):
        await world.outputs.add("dm-cs", "..", data(b"x"))
    root = world.outputs.files.root
    assert [p for p in root.rglob("*") if p.is_file()] == []
    # One conversation cannot write into another's output.
    made = await world.outputs.add("dm-cs", "a.md", data(b"x"))
    await world.routing.owner_dm("main")
    with pytest.raises(KeyError):
        await world.outputs.add("dm-main", "a.md", data(b"y"), replaces=made["id"])


async def test_a_signed_path_serves_one_version_for_an_hour(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.routing.owner_dm("cs")
    made = await world.outputs.add("dm-cs", "a.md", data(b"one"))
    await world.outputs.add("dm-cs", "a.md", data(b"two"), replaces=made["id"])
    url = (await world.outputs.get(made["id"]))["versions"][1]["url"]
    assert read(world, url) == b"one"
    for other in (
        url.replace("/1/", "/2/"),
        url.replace("files/a.md", "files/../../2/files/a.md"),
        url.replace("files/a.md", "files/../../../../secrets.json"),
        url.replace("files/a.md", "archive.zip"),
        url.replace("files/a.md", "files"),
        url.replace("-", "-0", 1),
        url.replace("/files/", "/files/9", 1),
        url.replace("/1/", "/²/"),
        url.replace("-", "-é", 1),
        url.replace("a.md", "a\0.md"),
        url.replace("a.md", "a" * 300),
    ):
        assert read(world, other) is None, other

    clock = [1_700_000_000.0 // 3600 * 3600]
    monkeypatch.setattr("prakta.outputs.files.time.time", lambda: clock[0])
    url = (await world.outputs.get(made["id"]))["versions"][1]["url"]
    clock[0] += 3599
    # A page that is open reloads when its address changes.
    assert (await world.outputs.get(made["id"]))["versions"][1]["url"] == url
    clock[0] += 3599
    assert read(world, url) == b"one"
    clock[0] += 3600
    assert read(world, url) is None


async def test_files_of_a_version_never_recorded_are_in_nobodys_way(world: World) -> None:
    await world.routing.owner_dm("cs")
    made = await world.outputs.add("dm-cs", "a.md", data(b"one"))
    for version in (2, 3):
        # What a server stopped in between leaves behind.
        left = world.outputs.files.folder(made["id"], version)
        left.mkdir(parents=True)
        (left / "half.md").write_text("half")
    await world.outputs.add("dm-cs", "a.md", data(b"two"), replaces=made["id"])
    await world.outputs.restore(made["id"], 1)
    latest = world.outputs.files.folder(made["id"], 3)
    assert [f.name for f in latest.iterdir()] == ["a.md"]


async def test_comments_reach_the_bot_as_one_message(world: World) -> None:
    task_id = await task(world)
    made = await world.outputs.add(task_id, "page.html", data(b"<h1>x"), title="账单页")
    world.script("cs", reply("改好了。"))
    comments = [
        {"place": "账单", "text": "标题改大", "path": "body > h1"},
        {"place": "换成月付", "text": "放到最上面", "path": ""},
    ]
    sent = await world.outputs.comment(made["id"], comments, more="别的都好。")
    assert sent["id"] == made["id"]
    await world.settle()
    asked = [m.text for m in world.models["cs"].requests[-1].messages if m.role == "user"][-1]
    text = (
        "对「账单页」第 1 版的意见：\n1. 「账单」：标题改大\n2. 「换成月付」：放到最上面\n\n"
        "别的都好。"
    )
    assert asked.startswith(text)
    assert f"`hand_over`, as what replaces {made['id']}" in asked and "1: body > h1" in asked
    entries = (await world.sessions.entry_page(task_id))["items"]
    assert [e["text"] for e in entries if e["speaker"]["kind"] == "owner"][-1] == text
    with pytest.raises(ValueError, match="what to change"):
        await world.outputs.comment(made["id"], [])

    # A main chat hands over by command, so it is told that one.
    await world.routing.owner_dm("cs")
    other = await world.outputs.add("dm-cs", "a.md", data(b"x"))
    await world.outputs.comment(other["id"], [{"place": "x", "text": "y"}])
    await world.settle()
    told = [m.text for m in world.models["cs"].requests[-1].messages if m.role == "user"][-1]
    assert f"`prakta output add <path> --replaces {other['id']}`" in told
    assert "hand_over" not in told
    with pytest.raises(KeyError):
        await world.outputs.comment(made["id"], comments, version=9)


async def test_the_owners_own_versions(world: World) -> None:
    task_id = await task(world)
    made = await world.outputs.add(task_id, "a.md", data("第一版".encode()), title="说明")
    calls = len(world.models["cs"].requests)
    mine = await world.outputs.correct(made["id"], "我改的", base=1)
    assert (mine["version"], mine["made_by"]["kind"]) == (2, "owner")
    with pytest.raises(OutputConflict):
        await world.outputs.correct(made["id"], "晚了", base=1)
    back = await world.outputs.restore(made["id"], 1)
    assert back["version"] == 3
    detail = await world.outputs.get(made["id"])
    assert (detail["versions"][0]["from_version"], read(world, detail["versions"][0]["url"])) == (
        1,
        "第一版".encode(),
    )
    with pytest.raises(ValueError, match="latest"):
        await world.outputs.restore(made["id"], 3)
    # The Bot is told with the next message and not woken for it.
    await world.settle()
    assert len(world.models["cs"].requests) == calls
    await world.routing.owner_message("好了", conversation_id=task_id)
    await world.settle()
    asked = [m.text for m in world.models["cs"].requests[-1].messages if m.role == "user"][-1]
    assert "corrected the output" in asked and "went back to version 1" in asked

    page = await world.outputs.add(task_id, "a.html", data(b"<p>"))
    with pytest.raises(ValueError, match="text"):
        await world.outputs.correct(page["id"], "x", base=1)
    renamed = await world.outputs.rename(page["id"], " 页面 ")
    assert renamed["title"] == "页面"
    await world.outputs.remove(page["id"])
    assert [o["id"] for o in await world.outputs.of_session(task_id)] == [made["id"]]
    assert not world.outputs.files.folder(page["id"], 1).exists()


async def test_what_workers_make_belongs_to_their_task(world: World) -> None:
    task_id = await task(world)
    at = "2026-12-23T09:00:00+08:00"
    world.workers.add(
        "w-task",
        conversation_id=task_id,
        branch_id="relaydesk/old-idea",
        started_at=at,
        last_activity_at=at,
    )
    world.workers.add("w-own", conversation_id=None)
    made = await world.outputs.add("w-task", "a.md", data(b"x"))
    assert (made["session_id"], made["made_by"]) == (task_id, {"kind": "worker", "id": "cc"})
    [first, changes] = await world.outputs.of_session(task_id)
    assert_matches("listOutputs", 200, {"items": [first, changes]})
    assert (first["id"], changes["kind"], changes["name"]) == (made["id"], "changes", "old-idea")
    assert (changes["changes"]["added"], changes["changes"]["removed"]) == (3, 1)

    world.script("cs", reply("转给它了。"))
    place = {"place": "app.py 第 3 行", "text": "别写死", "path": ""}
    await world.outputs.comment(changes["id"], [place])
    await world.settle()
    asked = [m.text for m in world.models["cs"].requests[-1].messages if m.role == "user"][-1]
    assert "app.py 第 3 行" in asked
    assert "the Worker w-task. Pass them on to it with `send_message`." in asked

    # Beside a page a Bot has the command line only.
    setup = (await world.routing.setup_conversation("plugin-x", "X"))["id"]
    world.workers.add(
        "w-setup",
        conversation_id=setup,
        branch_id="relaydesk/old-idea",
        started_at=at,
        last_activity_at=at,
    )
    [changes] = await world.outputs.of_session(setup)
    world.script("main", reply("转给它了。"))
    await world.outputs.comment(changes["id"], [place])
    await world.settle()
    asked = [m.text for m in world.models["main"].requests[-1].messages if m.role == "user"][-1]
    assert "Pass them on to it with `prakta worker send w-setup --text …`." in asked

    own = await world.outputs.add("w-own", "b.md", data(b"x"), title="B")
    assert own["session_id"] == "w-own"
    await world.outputs.comment(own["id"], [place])
    [(to, text)] = world.workers.sent
    assert to == "w-own" and text.startswith("对「B」第 1 版的意见")
    assert f'"$PRAKTA_CLI" output add <path> --replaces {own["id"]}`' in text


async def test_a_plugin_opens_what_nothing_built_in_shows(world: World) -> None:
    class Decks:
        opened: ClassVar[list[OpenedFile]] = []

        def openers(self) -> list[dict[str, Any]]:
            return [{"id": "slides.deck", "extensions": [".PPTX"]}]

        async def open_file(self, opener: str, file: OpenedFile) -> dict[str, Any]:
            self.opened.append(file)
            Path(file.work_dir, "p1.png").write_bytes(b"page one")
            return {"type": "pages", "pages": [{"image": "p1.png"}], "ratio": 1.5}

    world.outputs.plugins = cast(Any, Decks())
    await world.routing.owner_dm("cs")
    made = await world.outputs.add("dm-cs", "deck.pptx", data(b"PK\x00"))
    assert (made["kind"], made["opener"]) == ("file", "slides.deck")
    opened = await world.outputs.open_with_plugin(made["id"])
    assert (opened["shape"]["type"], read(world, opened["files_url"] + "p1.png")) == (
        "pages",
        b"page one",
    )
    [file] = Decks.opened
    assert (file.name, Path(file.path).read_bytes()) == ("deck.pptx", b"PK\x00")
    other = await world.outputs.add("dm-cs", "a.zip", data(b"PK\x00"))
    with pytest.raises(KeyError):
        await world.outputs.open_with_plugin(other["id"])


async def test_changes_go_out_live(world: World) -> None:
    frames: list[tuple[str, str, Any]] = []

    async def publish(topic: str, op: str, sent: Any) -> None:
        frames.append((topic, op, sent))

    world.outputs.live = type("L", (), {"publish_now": staticmethod(publish)})()  # type: ignore[assignment]
    await world.routing.owner_dm("cs")
    made = await world.outputs.add("dm-cs", "a.md", data(b"x"))
    await world.outputs.remove(made["id"])
    assert [(t, op) for t, op, _ in frames] == [("outputs", "upsert"), ("outputs", "remove")]
    assert frames[1][2] == {"id": made["id"], "session_id": "dm-cs"}
