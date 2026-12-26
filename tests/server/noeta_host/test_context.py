"""What a past model call was sent, against what real noeta really sent."""

from __future__ import annotations

from typing import Any

import pytest
from noeta.core.types import ModelRequest, ToolResult, Usage
from noeta.testing import reply

from prakta.models import Source
from prakta.noeta_host import CallContext
from prakta_sdk import ModelSource, SourceModel
from tests.server.noeta_host.test_noeta_host import World, skill, start
from tests.server.noeta_host.test_noeta_host import world as world  # the fixture


async def context_of(world: World, task_id: str, call: int) -> CallContext:
    seqs = [e.seq for e in await world.host.events(task_id) if e.type == "ModelCalled"]
    return await world.host.context_at(task_id, seqs[call])


def texts(context: CallContext, kind: str) -> list[str]:
    return [part.text for part in context.parts if part.kind == kind]


def sent(request: ModelRequest) -> str:
    """Every text of a request's messages, tool results too."""
    out: list[str] = []
    for message in request.messages:
        for block in message.content:
            inner: list[Any] = block.content if isinstance(block, ToolResult) else [block]
            out += [b.text for b in inner if getattr(b, "text", "")]
    return "\n".join(out)


async def test_a_past_call_shows_what_it_was_sent_and_nothing_later(world: World) -> None:
    skill(world.data / "skills", "write-documents", "Write documents for everyone")
    (world.root / "note.txt").write_text("the note says 42\n")
    await start(world)
    index = world.memory("main") / "MEMORY.md"
    index.write_text("- [Refunds](refunds.md) — how they are done\n")
    world.provider.add(
        reply("Reading it", ("Read", {"file_path": str(world.root / "note.txt")})),
        reply("It says 42"),
        reply("You are welcome"),
    )
    task_id = await world.host.create_task("main", "What does the note say?")
    seen = (await world.host.wait(task_id, timeout=30)).last_seq
    await world.host.send(task_id, "Thanks")
    await world.host.wait(task_id, after=seen, timeout=30)

    first, second, third = [await context_of(world, task_id, n) for n in range(3)]

    assert texts(first, "messages") == ["What does the note say?"]
    assert texts(first, "replies") == [] and texts(first, "results") == []
    assert [t.startswith("Reading it") for t in texts(second, "replies")] == [True]
    (result,) = [p for p in second.parts if p.kind == "results"]
    assert result.name == "Read" and "the note says 42" in result.text
    assert "Thanks" not in texts(second, "messages")
    assert texts(third, "messages")[-1] == "Thanks"
    assert "It says 42" in texts(third, "replies")

    # What the Bot is told besides: each with its own kind.
    named = {(p.kind, p.name) for p in first.parts}
    assert ("instructions", str(world.data / "USER.md")) in named
    assert ("memory", str(index)) in named
    assert ("tools", "Read") in named
    assert "how they are done" in "".join(texts(first, "memory"))
    assert "write-documents" in "".join(texts(first, "skills"))
    assert "You are main." in "".join(texts(first, "instructions"))

    # Every text noeta sent is in one of the parts, and nothing else is.
    for context, request in zip([first, second, third], world.provider.requests, strict=True):
        shown = "\n".join(p.text for p in context.parts)
        for line in filter(str.strip, sent(request).splitlines()):
            assert line in shown
        assert [p.name for p in context.parts if p.kind == "tools"] == [
            t.name for t in request.tools
        ]
        assert context.model == request.model
        assert all(p.tokens > 0 for p in context.parts)


async def test_a_summary_takes_the_place_of_what_it_replaced(world: World) -> None:
    await start(world)
    full = Usage(uncached=120_000, output=5)
    world.provider.add(
        reply("The password is swordfish"),
        reply("Nothing to add", usage=full),
        reply("<summary>They talked about a password</summary>"),
        reply("Fine"),
    )
    task_id = await world.host.create_task("main", "Tell me the password")
    for text in ("Anything else?", "And now?"):
        seen = (await world.host.wait(task_id, timeout=30)).last_seq
        await world.host.send(task_id, text)
        await world.host.wait(task_id, after=seen, timeout=30)

    before, after = await context_of(world, task_id, 1), await context_of(world, task_id, 2)
    assert texts(before, "messages") == ["Tell me the password", "Anything else?"]
    assert texts(before, "replies") == ["The password is swordfish"]
    assert texts(before, "summary") == []
    (summary,) = texts(after, "summary")
    assert "They talked about a password" in summary
    assert not any("swordfish" in part.text for part in after.parts)
    assert texts(after, "messages") == ["And now?"]
    # The instructions are put back in front of the summary.
    assert ("instructions", str(world.data / "USER.md")) in {(p.kind, p.name) for p in after.parts}


async def test_a_model_that_takes_more_is_summarized_later(world: World) -> None:
    async def takes(tokens: int) -> None:
        models = (SourceModel("scripted-model", context_window=tokens),)
        found = ModelSource(api="openai_compat", base_url="http://one.invalid", models=models)
        world.host.models.add_source(Source(id="one", title="One", found=found))
        await world.host.models.refresh()

    await takes(1_000_000)
    try:
        await start(world)
        full = Usage(uncached=120_000, output=5)
        world.provider.add(reply("swordfish", usage=full), reply("Nothing to add"))
        task_id = await world.host.create_task("main", "Tell me the password")
        seen = (await world.host.wait(task_id, timeout=30)).last_seq
        await world.host.send(task_id, "Anything else?")
        await world.host.wait(task_id, after=seen, timeout=30)
        context = await context_of(world, task_id, 1)
    finally:
        await takes(0)
    assert texts(context, "summary") == []
    assert texts(context, "replies") == ["swordfish"]
    assert (context.window, context.window_known) == (1_000_000, True)


async def test_a_continued_conversation_shows_what_it_goes_on_from(world: World) -> None:
    await start(world, "main", "cs")
    world.provider.add(reply("Hello from cs"), reply("Hello from main"))
    first = await world.host.create_task("cs", "Hi")
    await world.host.wait(first, timeout=30)
    await world.host.cancel(first, "handed over")
    second = await world.host.create_task("main", "Go on", history_from=first)
    await world.host.wait(second, timeout=30)

    context = await context_of(world, second, 0)
    assert texts(context, "messages") == ["Hi", "Go on"]
    assert texts(context, "replies") == ["Hello from cs"]


async def test_a_model_noeta_does_not_know_has_an_assumed_window(world: World) -> None:
    world.provider.add(reply("ok"))
    await start(world)
    task_id = await world.host.create_task("main", "hi")
    await world.host.wait(task_id, timeout=30)
    context = await context_of(world, task_id, 0)
    assert context.window > 0 and not context.window_known


async def test_a_context_is_held_against_what_its_model_takes(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(world.host.models, "context_window", {"scripted-model": 1_000_000}.get)
    world.provider.add(reply("ok"))
    await start(world)
    task_id = await world.host.create_task("main", "hi")
    await world.host.wait(task_id, timeout=30)
    context = await context_of(world, task_id, 0)
    assert (context.window, context.window_known) == (1_000_000, True)


async def test_only_a_model_call_has_a_context(world: World) -> None:
    world.provider.add(reply("ok"))
    await start(world)
    task_id = await world.host.create_task("main", "hi")
    await world.host.wait(task_id, timeout=30)
    for seq in (1, 9_999):
        with pytest.raises(KeyError):
            await world.host.context_at(task_id, seq)
