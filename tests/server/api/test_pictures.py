"""Pictures the owner sends: kept, named in the message, shown in the timeline."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest

from prakta import config
from prakta.routing import with_pictures, without_places
from prakta_sdk import Channel, ChannelHost, InboundFile, InboundMessage, OutboundMessage
from tests.spec.contract import assert_matches

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


async def _sent(http: Any, content: bytes = PNG, **params: str) -> dict[str, Any]:
    answer = await http.post("/api/pictures", params=params, content=content)
    assert answer.status_code == 201, answer.text
    assert_matches("addPicture", 201, answer.json())
    return answer.json()


async def _owner_entry(http: Any, session_id: str) -> dict[str, Any]:
    for _ in range(100):
        page = await http.get(f"/api/sessions/{session_id}/entries")
        assert_matches("listSessionEntries", 200, page.json())
        for entry in page.json()["items"]:
            if entry["speaker"]["kind"] == "owner":
                return entry
        await asyncio.sleep(0.05)
    raise AssertionError("the message never reached the timeline")


async def test_a_picture_goes_along_with_a_message(world: dict[str, Any]) -> None:
    http = world["http"]
    await world["container"].routing.owner_dm("main")
    picture = await _sent(http, name="a [1]/shot.html", session_id="dm-main")
    assert picture["name"] == "shot.png"
    # In the conversation's own folder: all that a Bot in a chat with others may see.
    [kept] = (config.received_dir() / "dm-main").iterdir()
    assert picture["mention"] == f"[received file: {kept}]" and kept.read_bytes() == PNG
    shown = await http.get(picture["url"])
    assert (shown.status_code, shown.content) == (200, PNG)
    assert shown.headers["content-type"] == "image/png"
    assert "sandbox" in shown.headers["content-security-policy"]

    said = await http.post(
        "/api/sessions/dm-main/messages", json={"text": f"what is this\n{picture['mention']}"}
    )
    assert_matches("sendSessionMessage", 201, said.json())
    entry = await _owner_entry(http, "dm-main")
    for one in (said.json()["entry"], entry):
        assert one["text"] == "what is this"
        assert one["pictures"] == [{"name": "shot.png", "url": picture["url"]}]


async def test_a_task_may_be_no_more_than_a_picture(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http = world["http"]

    async def unnamed(text: str) -> str:
        return ""

    # Else the model's name for the task may come before the answer.
    monkeypatch.setattr(world["container"].things, "short_name", unnamed)
    picture = await _sent(http, name="截图.png")
    task = await http.post("/api/tasks", json={"prompt": picture["mention"]})
    assert task.status_code == 201, task.text
    assert (task.json()["title"], task.json()["goal"]) == ("截图.png", "截图.png")
    entry = await _owner_entry(http, task.json()["id"])
    assert (entry["text"], entry["pictures"][0]["url"]) == ("", picture["url"])


async def test_an_answer_shows_its_picture_and_never_its_place(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, container = world["http"], world["container"]
    named: list[str] = []

    async def name(text: str) -> str:
        named.append(text)
        return ""

    monkeypatch.setattr(container.things, "short_name", name)
    picture = await _sent(http, name="图.png")
    prompt = f"look\n{picture['mention']}"
    task_id = (await http.post("/api/tasks", json={"prompt": prompt})).json()["id"]
    ask = await container.asks.ask_owner(
        task_id=task_id, root_id=task_id, call_id="c1", question="Which?", options=[]
    )
    answer = await http.post(f"/api/asks/{ask['id']}/answer", json={"text": picture["mention"]})
    assert answer.json()["ask"]["answer"]["text"] == "图.png"

    entries: list[dict[str, Any]] = []
    for _ in range(100):
        entries = (await http.get(f"/api/sessions/{task_id}/entries")).json()["items"]
        if sum("pictures" in entry for entry in entries) == 2:
            break
        await asyncio.sleep(0.05)
    assert [e["pictures"][0]["url"] for e in entries if "pictures" in e] == [picture["url"]] * 2
    trace = await http.get(f"/api/sessions/{task_id}/trace")
    for shown in (json.dumps(entries), trace.text, *named):
        assert "received file" not in shown
    assert "图.png" in trace.text and named == ["look\n图.png"]


async def test_a_picture_shows_what_to_set_up(world: dict[str, Any]) -> None:
    http = world["http"]
    picture = await _sent(http, name="wanted.png")
    body = {"text": f"like this\n{picture['mention']}"}
    setup = await http.post("/api/setup/bot/main/messages", json=body)
    entry = await _owner_entry(http, setup.json()["session_id"])
    assert (entry["text"], entry["pictures"][0]["url"]) == ("like this", picture["url"])


async def test_a_worker_is_named_after_words_not_after_places(world: dict[str, Any]) -> None:
    http, container = world["http"], world["container"]
    here = {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    project = await container.projects.create_project(here)
    picture = await _sent(http, name="shot.png")
    started = await http.post(
        "/api/sessions",
        json={
            "kind": "worker",
            "worker": "scripted",
            "prompt": picture["mention"],
            "project_id": project["id"],
        },
    )
    assert started.status_code == 201, started.text
    assert started.json()["title"] == "shot.png"


def test_only_lines_the_server_wrote_become_pictures() -> None:
    root = config.received_dir()
    line = f"[received file: {root}/web/pasted-01234567-a.png]"
    url = "/api/pictures/web/pasted-01234567-a.png"
    assert with_pictures(f"one\n{line}\ntwo\n{line}") == (
        "one\ntwo",
        [{"name": "a.png", "url": url}] * 2,
    )
    # Written by hand, of another kind, or from a home before this one.
    for text, shown in (
        ("[received file: a.png]", "[received file: a.png]"),
        ("[received file: /etc/01234567-a.png]", "a.png"),
        (f"[received file: {root}/web/../01234567-a.png]", "a.png"),
        (f"see\n[received file: {root}/web/01234567-plan.pdf]", "see\nplan.pdf"),
    ):
        assert with_pictures(text) == (shown, [])
    began = time.monotonic()
    without_places("[received file: /01234567-" * 6000)
    assert time.monotonic() - began < 1


class Chat(Channel):
    name = "bot"

    async def run(self, host: ChannelHost) -> None:
        await asyncio.Event().wait()

    async def send(self, msg: OutboundMessage) -> str:
        return "sent"

    async def fetch(self, msg: InboundMessage, file: InboundFile) -> bytes:
        return PNG


async def test_what_the_owner_pasted_stays_when_files_of_the_chat_go(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, routing = world["http"], world["container"].routing
    monkeypatch.setattr("prakta.routing.received.KEPT", 2)
    await routing.register_channel("bot", Chat())
    await routing.create_binding(
        {"channel": "bot", "match_type": "group", "chat_id": "g", "agent_id": "main"}
    )

    async def said(n: int) -> None:
        await routing.inbound(
            InboundMessage(
                channel="bot",
                chat_id="g",
                chat_kind="group",
                sender_id="u",
                sender_name="Bob",
                is_owner=False,
                text="@bot see",
                message_id=f"m{n}",
                mentions_bot=True,
                files=(InboundFile(f"k{n}", f"{n}.png"),),
            )
        )

    await said(0)
    [chat] = [c["id"] for c in await routing.conversations() if c["place_kind"] == "chat"]
    for _ in range(100):
        entries = (await http.get(f"/api/sessions/{chat}/entries")).json()["items"]
        if shown := [e for e in entries if "pictures" in e]:
            break
        await asyncio.sleep(0.05)
    # A picture from a chat shows like one that was pasted.
    assert (shown[0]["speaker"]["name"], shown[0]["pictures"][0]["name"]) == ("Bob", "0.png")
    assert (await http.get(shown[0]["pictures"][0]["url"])).content == PNG

    names = [*("😀" * 80 for _ in range(4)), "a"]
    pasted = [
        await _sent(http, PNG + bytes([n]), name=name, session_id=chat)
        for n, name in enumerate(names)
    ]
    for n in range(1, 4):
        await said(n)
    kept = {path.name.split("-")[-1] for path in (config.received_dir() / chat).iterdir()}
    assert {"2.png", "3.png"} <= kept and not {"0.png", "1.png"} & kept
    for picture in pasted:
        assert (await http.get(picture["url"])).status_code == 200


async def test_only_pictures_are_kept_and_served(world: dict[str, Any]) -> None:
    http = world["http"]
    for content in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"<html>", b""):
        refused = await http.post("/api/pictures", params={"name": "a.png"}, content=content)
        assert refused.status_code == 422, refused.text
    assert (
        await http.post("/api/pictures", params={"session_id": "nope"}, content=PNG)
    ).status_code == 404

    # What a chat sent under a picture's name, and what lies elsewhere.
    folder = config.received_dir() / "chat-1"
    folder.mkdir(parents=True)
    (folder / "00000000-a.png").write_text("<script>")
    (config.home_dir() / "x.png").write_bytes(PNG)
    (folder / "00000000-b.png").symlink_to(config.home_dir() / "x.png")
    for place in (
        "chat-1/00000000-a.png",
        "chat-1/00000000-b.png",
        "chat-1/none.png",
        "%2e%2e/x.png",
    ):
        assert (await http.get(f"/api/pictures/{place}")).status_code == 404, place


async def test_too_large_a_picture_is_refused(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prakta.api.pictures_routes.MAX_PICTURE", 30)
    refused = await world["http"].post("/api/pictures", content=PNG)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "too_large")


async def test_a_worker_on_another_machine_takes_none(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    http, container = world["http"], world["container"]
    here = {"machine_id": world["daemon"].machine_id, "path": str(world["repo"])}
    project = await container.projects.create_project(here)
    started = await http.post(
        "/api/sessions",
        json={
            "kind": "worker",
            "worker": "scripted",
            "prompt": "look",
            "project_id": project["id"],
            "branch": {"mode": "existing", "name": "main"},
            "read_only": True,
        },
    )
    session_id = started.json()["id"]
    listed = await container.machines.list_machines()

    def main_is(here: bool) -> None:
        async def machines() -> list[dict[str, Any]]:
            return [{**machine, "is_main": here} for machine in listed]

        monkeypatch.setattr(container.machines, "list_machines", machines)

    main_is(True)
    picture = await _sent(http, session_id=session_id)
    told = await http.post(
        f"/api/sessions/{session_id}/messages", json={"text": f"and this\n{picture['mention']}"}
    )
    assert told.json()["entry"]["pictures"][0]["url"] == picture["url"]
    main_is(False)
    refused = await http.post("/api/pictures", params={"session_id": session_id}, content=PNG)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "unsupported")


async def test_many_at_once_are_all_kept(world: dict[str, Any]) -> None:
    sent = await asyncio.gather(*(_sent(world["http"], PNG + bytes([n])) for n in range(12)))
    places = {re.findall(r"received file: (.*)\]", one["mention"])[0] for one in sent}
    assert len(places) == 12 and all(Path(place).is_file() for place in places)
