# ruff: noqa: RUF001
"""First run with no model set up: the owner's first message gets a plain
ask (and a note in the conversation) saying where to add one, not an
internal error."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from noeta.testing import ScriptedProvider, reply
from psycopg import sql

from prakta.app import Container, build_container
from prakta.config import Config


@pytest.fixture
async def container(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Container]:
    name = f"prakta_e2e_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    monkeypatch.setenv("PRAKTA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(
        "PRAKTA_DATABASE_URL", urlunparse(urlparse(database_url)._replace(path=f"/{name}"))
    )
    for key in ("PRAKTA_DATA_DIR", "PRAKTA_SECRETS_FILE", "PRAKTA_WORK_DIR"):
        monkeypatch.delenv(key, raising=False)
    built = build_container(config=Config.from_env())
    await built.start()
    try:
        yield built
    finally:
        await built.stop()
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (name,),
            )
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


async def until(check: Any, timeout: float = 20.0) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not (value := await check()):
        if loop.time() > deadline:
            raise TimeoutError("condition not met")
        await asyncio.sleep(0.05)
    return value


async def test_a_turn_without_a_default_model_asks_the_owner_to_add_one(
    container: Container,
) -> None:
    async def failure_asks() -> list[dict[str, Any]]:
        return [a for a in await container.asks.list_open() if a["source"] == "system"]

    first = await container.routing.owner_message("在吗", agent_id="main")
    [ask] = await until(failure_asks)
    assert ask["title"] == "还没设默认模型：到 设置 → 模型来源 加一个"
    assert ask["session_id"] == first.conversation_id
    assert [f["label"] for f in ask["facts"]] == ["问题", "怎么改", "影响"]
    assert "internal_error" not in ask["question"]

    async def noted() -> list[str]:
        page = await container.sessions.entry_page(first.conversation_id)
        return [str(e["text"]) for e in page["items"] if e["kind"] == "note"]

    [note] = await until(noted)
    assert note == "这一轮没做完：还没设默认模型：到 设置 → 模型来源 加一个"

    # Another conversation failing for the same reason adds no second ask.
    await container.routing.owner_message("在吗", agent_id="review")
    await asyncio.sleep(1.0)
    assert len(await failure_asks()) == 1

    # Once a model is set, the next message is answered.
    await container.asks.answer(ask["id"], picked_index=0)
    container.models.register_provider_factory(
        "scripted", lambda **_: ScriptedProvider([reply("在的。")])
    )
    await container.models.create_provider(
        {"name": "Scripted", "kind": "scripted", "models": ["first-model"]}
    )
    await container.models.set_default_model("first-model")
    await container.routing.owner_message("现在呢", agent_id="main")

    async def replied() -> bool:
        page = await container.sessions.entry_page(first.conversation_id)
        return any(e.get("text") == "在的。" for e in page["items"])

    await until(replied)
