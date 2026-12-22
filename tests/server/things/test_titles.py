# ruff: noqa: RUF001
"""Thing titles: a short name from the default model, the cut root message
as the fallback, and renames."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from noeta.testing import ScriptedProvider, reply

from prakta.auth import Auth
from prakta.db import Database
from prakta.live import Live
from prakta.models import Models
from prakta.things import Participant, Things
from tests.server.things.conftest import CC, CS, FakeSource

ROOT_TEXT = "调用一直报 502，从中午开始的，帮看下"


class GatedProvider(ScriptedProvider):
    """A scripted model whose answers wait for :attr:`gate`."""

    def __init__(self, *steps: Any) -> None:
        super().__init__(steps)
        self.gate = asyncio.Event()

    async def complete(self, request: Any, on_delta: Any = None) -> Any:
        await self.gate.wait()
        return await super().complete(request, on_delta)


async def models_with(db: Database, tmp_path: Path, provider: ScriptedProvider) -> Models:
    models = Models(db, Auth(db, secrets_path=tmp_path / "secrets.json"))
    await models.start()
    models.register_provider_factory("scripted", lambda **_: provider)
    await models.create_provider({"name": "S", "kind": "scripted", "models": ["cheap"]})
    return models


async def start_from_chat(things: Things, source: FakeSource) -> str:
    source.add(Participant("cs-502", "conversation", CS, "oncall"))
    source.add(Participant("w502", "worker", CC, "fix-502"))
    await things.record_cause(
        session_id="cs-502",
        cause_kind="channel_message",
        ref="tg:g:502",
        task_id="cs-502",
        turn_seq=1,
        text=ROOT_TEXT,
    )
    return await things.record_start("w502", {"kind": "conversation_turn", "session_id": "cs-502"})


async def title_of(things: Things, thing_id: str) -> str:
    return (await things.get(thing_id))["title"]


async def until_title(things: Things, thing_id: str, title: str) -> None:
    for _ in range(100):
        if await title_of(things, thing_id) == title:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(await title_of(things, thing_id))


async def test_a_new_thing_is_named_by_the_default_model(
    things: Things, source: FakeSource, db: Database, tmp_path: Path, live: Live
) -> None:
    provider = GatedProvider(reply(json.dumps({"title": "「修 502」"})))
    things.register_completion((await models_with(db, tmp_path, provider)).complete)

    thing_id = await start_from_chat(things, source)
    # The thing exists before the model answers, titled by its root message.
    assert await title_of(things, thing_id) == ROOT_TEXT

    async with live.subscribe([f"thing:{thing_id}"]) as sub:
        provider.gate.set()
        event = await sub.get(timeout=5)
        assert event.op == "upsert" and event.data["title"] == "修 502"
    assert await title_of(things, thing_id) == "修 502"

    [request] = provider.requests
    assert request.model == "cheap" and request.output_schema is not None
    assert ROOT_TEXT in request.messages[0].text
    await things.stop()


async def test_a_failed_naming_keeps_the_cut_message_and_is_logged(
    things: Things,
    source: FakeSource,
    db: Database,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = ScriptedProvider([RuntimeError("gateway down")])
    things.register_completion((await models_with(db, tmp_path, provider)).complete)

    with caplog.at_level(logging.WARNING, logger="prakta.things"):
        thing_id = await start_from_chat(things, source)
        for _ in range(100):
            if any("naming" in r.message for r in caplog.records):
                break
            await asyncio.sleep(0.05)

    assert any("gateway down" in r.message for r in caplog.records)
    assert await title_of(things, thing_id) == ROOT_TEXT
    await things.stop()


async def test_without_a_default_model_the_cut_message_stays(
    things: Things, source: FakeSource, db: Database, tmp_path: Path
) -> None:
    models = Models(db, Auth(db, secrets_path=tmp_path / "secrets.json"))
    await models.start()
    things.register_completion(models.complete)

    thing_id = await start_from_chat(things, source)
    await things.stop()
    assert await title_of(things, thing_id) == ROOT_TEXT


async def test_set_title_changes_and_publishes(
    things: Things, source: FakeSource, live: Live
) -> None:
    thing_id = await start_from_chat(things, source)
    assert await title_of(things, thing_id) == ROOT_TEXT

    async with live.subscribe([f"thing:{thing_id}"]) as sub:
        await things.set_title(thing_id, "修 502")
        event = await sub.get(timeout=5)
        assert event.op == "upsert" and event.data["title"] == "修 502"

    assert await title_of(things, thing_id) == "修 502"


async def test_a_title_set_while_naming_stays(
    things: Things, source: FakeSource, db: Database, tmp_path: Path
) -> None:
    provider = GatedProvider(reply(json.dumps({"title": "修 502"})))
    things.register_completion((await models_with(db, tmp_path, provider)).complete)

    thing_id = await start_from_chat(things, source)
    await things.set_title(thing_id, "502 那件事")
    provider.gate.set()
    for _ in range(100):
        if provider.requests:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.1)
    assert await title_of(things, thing_id) == "502 那件事"
    await things.stop()
