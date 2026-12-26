"""One list of models over the sources, the defaults, and the strength that
is really sent."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from noeta.backends.providers._anthropic_wire import thinking_param
from noeta.backends.providers.openai_compat import OpenAICompatProvider
from noeta.core.errors import ModelError
from noeta.core.models import model_family
from noeta.core.runner.runtime import catalog_output_ceiling
from noeta.core.types import Image, Message, ModelRequest, user
from noeta.plugins.compaction.summary import fallback_request
from noeta.plugins.compaction.window import derive_window
from noeta.testing import ScriptedProvider, reply
from noeta.toolkit.side_requests import side_request

from prakta.db import Database
from prakta.models import ASSUMED_WINDOW, STRENGTHS, Models, Source, build_provider
from prakta_sdk import ModelSource, SourceModel
from tests.spec.contract import assert_matches


def source(
    name: str = "one",
    *models: str,
    provider: Any = None,
    **extra: Any,
) -> Source:
    found = ModelSource(
        api="openai_compat",
        base_url=f"http://{name}.invalid/v1",
        api_key="sk-secret",
        models=tuple(SourceModel(id=m) for m in models),
    )
    factory: Callable[[ModelSource], Any] | None = (
        None if provider is None else lambda _source: provider
    )
    return Source(id=name, title=name.title(), found=found, factory=factory, **extra)


@pytest.fixture
async def models(db: Database) -> AsyncIterator[Models]:
    models = Models(db)
    await models.start()
    yield models
    await models.stop()


def request(model: str, effort: Any = None) -> ModelRequest:
    return ModelRequest(model=model, system=[], messages=[user("hi")], max_tokens=8, effort=effort)


# ------------------------------------------------------------------ the list


async def test_every_source_is_in_one_list_and_a_shared_name_is_qualified(models: Models) -> None:
    models.add_source(source("one", "fast", "deep"))
    models.add_source(source("two", "deep", "other"))
    await models.refresh()

    assert [m.id for m in models.list_models()] == ["fast", "deep", "two/deep", "other"]
    config = await models.config()
    assert_matches("getModels", 200, config)
    assert [(s["id"], s["model_count"]) for s in config["sources"]] == [("one", 2), ("two", 2)]
    assert "sk-secret" not in json.dumps(config)


async def test_usual_models_come_first_and_stay_so(models: Models, db: Database) -> None:
    models.add_source(source("one", "a", "b", "c"))
    await models.refresh()
    await models.set_usual("c", True)
    assert [m.id for m in models.list_models()] == ["c", "a", "b"]
    with pytest.raises(KeyError):
        await models.set_usual("nowhere", True)

    again = Models(db)
    again.add_source(source("one", "a", "b", "c"))
    await again.start()
    assert [m.id for m in again.list_models()] == ["c", "a", "b"]
    await again.set_usual("c", False)
    assert [m.id for m in again.list_models()] == ["a", "b", "c"]
    await again.stop()


def threshold(model: str) -> int:
    """The size at which noeta summarizes a conversation on ``model``."""
    return derive_window(model).threshold


async def test_the_context_window_is_noetas_then_the_owners_then_the_sources(
    models: Models, db: Database
) -> None:
    sized = ModelSource(
        api="openai_compat",
        base_url="http://one.invalid/v1",
        models=(
            SourceModel("claude-haiku-4-5", context_window=9_999),
            SourceModel("says-400k", context_window=400_000),
            SourceModel("says-nothing"),
        ),
    )
    one = Source(id="one", title="One", found=sized)
    models.add_source(one)
    await models.refresh()

    async def seen(of: Models) -> dict[str, tuple[int | None, str | None]]:
        rows = (await of.config())["models"]
        return {m["id"]: (m["context_window"], m["context_window_from"]) for m in rows}

    assumed = threshold("a model nobody listed")
    assert await seen(models) == {
        "claude-haiku-4-5": (200_000, "list"),
        "says-400k": (400_000, "source"),
        "says-nothing": (None, None),
    }
    assert threshold("says-400k") > 300_000
    assert threshold("says-nothing") == assumed

    await models.set_context_window("says-400k", 300_000)
    await models.set_context_window("says-nothing", 1_000_000)
    now = await seen(models)
    assert (now["says-400k"], now["says-nothing"]) == ((300_000, "owner"), (1_000_000, "owner"))
    assert_matches("getModels", 200, await models.config())
    assert threshold("says-400k") < 300_000 < 900_000 < threshold("says-nothing")
    # A plugin is told the owner's; the source's own list says the rest.
    told = {m.id: m.context_window for m in await models.connected()}
    assert (told["claude-haiku-4-5"], told["says-nothing"]) == (0, 1_000_000)

    again = Models(db)
    again.add_source(one)
    await again.start()
    assert await seen(again) == now
    await again.set_context_window("says-400k", None)
    await again.set_context_window("says-nothing", None)
    assert (await seen(again))["says-400k"] == (400_000, "source")
    assert again.context_window("says-nothing") is None
    assert derive_window("says-nothing").context_window == ASSUMED_WINDOW
    await again.stop()


async def test_a_context_window_goes_with_the_model_not_with_its_name_here(models: Models) -> None:
    listed = "claude-opus-5-5"
    for name in ("one", "two"):
        models.add_source(source(name, listed))
    await models.refresh()
    assert [(m.id, m.window_from) for m in models.list_models()] == [
        (listed, "list"),
        (f"two/{listed}", "list"),
    ]
    assert threshold(f"two/{listed}") > 900_000
    with pytest.raises(ValueError):
        await models.set_context_window(f"two/{listed}", 200_000)


async def test_a_number_of_thousands_is_not_taken_for_one_of_tokens(models: Models) -> None:
    reported = (SourceModel("in-thousands", context_window=128),)
    found = ModelSource(api="openai_compat", base_url="http://one.invalid", models=reported)
    models.add_source(Source(id="one", title="One", found=found))
    await models.refresh()
    assert models.context_window("in-thousands") is None
    assert threshold("in-thousands") == threshold("a model nobody listed")


async def test_a_context_window_that_cannot_be_meant_is_refused(models: Models) -> None:
    models.add_source(source("one", "a", "claude-haiku-4-5"))
    await models.refresh()
    for model, tokens in (("a", 256), ("a", 1_000_000_000), ("claude-haiku-4-5", 100_000)):
        with pytest.raises(ValueError):
            await models.set_context_window(model, tokens)
    with pytest.raises(KeyError):
        await models.set_context_window("nowhere", 100_000)


@pytest.mark.parametrize(
    "model", ["claude-of-tomorrow", "gpt-5-of-tomorrow", "gpt-of-old", "o4-of-old", "seed"]
)
@pytest.mark.parametrize("api", ["openai_compat", "anthropic", "openai_responses"])
async def test_a_known_context_window_changes_nothing_else_of_a_call(
    models: Models, model: str, api: Any
) -> None:
    model = f"{model}-over-{api}"  # noeta keeps a row for as long as the process runs

    def asked() -> list[Any]:
        """What noeta decides by a model's row."""
        picture = Image(media_type="image/png", data=b"hi")
        turn = Message(role="user", content=[picture])
        loud = ModelRequest(
            model=model, system=[], messages=[turn], max_tokens=16_384, thinking=True
        )
        side = side_request(model=model, identity="You name things", messages=[user("hi")])
        again = fallback_request(loud, ran_out=True)
        if api == "openai_compat":
            wire: Any = OpenAICompatProvider("http://a.invalid", "k").build_body(loud)
        else:
            wire = thinking_param(loud, 16_384)
        return [model_family(model), catalog_output_ceiling(model), side, wire, again.max_tokens]

    before = asked()
    found = ModelSource(api=api, base_url="http://one.invalid", models=(SourceModel(model),))
    models.add_source(Source(id="one", title="One", found=found))
    await models.refresh()
    await models.set_context_window(model, 500_000)
    assert threshold(model) > 400_000
    assert asked() == before


async def test_a_source_that_is_down_keeps_its_models_and_says_why(models: Models) -> None:
    models.add_source(source("one", "a"))
    await models.refresh()
    models.add_source(Source(id="one", title="One", error="no answer"))
    await models.refresh()

    assert [m.id for m in models.list_models()] == ["a"]
    [state] = (await models.config())["sources"]
    assert (state["error"], state["model_count"]) == ("no answer", 1)
    models.provider_for("a")


async def test_a_key_taken_away_is_used_no_more(models: Models) -> None:
    models.add_source(replace(source("one", "a"), given="key 1"))
    await models.refresh()
    models.add_source(Source(id="one", title="One", given="", error="not set up"))
    await models.refresh()
    assert models.list_models() == []
    with pytest.raises(KeyError):
        models.provider_for("a")


async def test_sources_that_cannot_be_read_do_not_stop_the_start(db: Database) -> None:
    async def broken() -> Any:
        raise RuntimeError("a bug")

    models = Models(db)
    models.register_sources(broken)
    await models.start()
    assert models.list_models() == []
    await models.stop()


async def test_new_models_are_told_to_listeners_once(models: Models) -> None:
    told: list[list[str]] = []

    async def listen() -> None:
        told.append([m.id for m in models.list_models()])

    models.on_change(listen)
    models.add_source(source("one", "a"))
    await models.refresh()
    await models.refresh()
    assert told == [["a"]]


async def test_the_defaults(models: Models, db: Database) -> None:
    with pytest.raises(LookupError):
        await models.default_model()
    assert (await models.config())["default_model"] == ""
    assert models.default_effort == "medium"

    # One model is still not a choice of the owner's.
    models.add_source(source("one", "a"))
    await models.refresh()
    assert (await models.config())["default_picked"] is False
    models.add_source(source("one", "a", "b"))
    await models.refresh()
    assert await models.default_model() == "a"
    assert (await models.config())["default_picked"] is False
    await models.set_default(model="b")
    assert (await models.config())["default_picked"] is True
    await models.set_default(effort="max")
    assert (await models.default_model(), models.default_effort) == ("b", "max")
    with pytest.raises(KeyError):
        await models.set_default(model="nowhere")
    for unknown in ("turbo", "ultra"):
        with pytest.raises(ValueError):
            await models.set_default(effort=unknown)

    again = Models(db)
    again.add_source(source("one", "a", "b"))
    await again.start()
    assert (await again.default_model(), again.default_effort) == ("b", "max")
    again.add_source(source("one", "a"))
    await again.refresh()
    # The picked one is gone for now: something still answers.
    assert await again.default_model() == "a"
    await again.stop()


@pytest.mark.parametrize(
    ("names", "best"),
    [
        (["claude-opus-4-5-20251101", "claude-opus-5-6", "claude-sonnet-5-6"], "claude-opus-5-6"),
        (["claude-opus-5-6-thinking", "claude-opus-5-6"], "claude-opus-5-6"),
        (["claude-opus-9-loadtest", "gpt-image-9", "claude-sonnet-5"], "claude-sonnet-5"),
        (["gpt-5-mini", "gpt-5", "gpt-5.2"], "gpt-5.2"),
        (["gemini-3-flash", "qwen3-max"], "qwen3-max"),
        (["gemini-3-flash"], "gemini-3-flash"),
        (["qwen3-max", "gemini-3-pro-latest", "gemini-3-flash"], "gemini-3-pro-latest"),
        (
            ["doubao-seedream-5", "doubao-seededit-3", "glm-5-flash", "doubao-seed-2"],
            "doubao-seed-2",
        ),
        (["my-own", "text-embedding-3"], "my-own"),
    ],
)
async def test_the_model_to_start_with(models: Models, names: list[str], best: str) -> None:
    models.add_source(source("one", *names))
    await models.refresh()
    # Until the owner picks one, it answers; with none known, the first does.
    assert (await models.config())["suggested_model"] == best
    assert await models.default_model() == best


async def test_what_a_plugin_is_told_of_the_models(models: Models) -> None:
    models.add_source(source("one", "a", "b"))
    await models.refresh()
    await models.set_default(model="b")
    told = await models.connected()
    assert [(m.id, m.api, m.base_url) for m in told] == [
        ("b", "openai_compat", "http://one.invalid/v1"),
        ("a", "openai_compat", "http://one.invalid/v1"),
    ]
    assert "sk-secret" not in repr(told)


# -------------------------------------------------------------- the provider


async def test_a_provider_lasts_until_its_address_or_key_changes(models: Models) -> None:
    models.add_source(source("one", "a"))
    await models.refresh()
    first = models.provider_for("a")
    models.add_source(source("one", "a", "b"))
    await models.refresh()
    assert models.provider_for("b") is first

    new_key = source("one", "a")
    assert new_key.found is not None
    models.add_source(replace(new_key, found=replace(new_key.found, api_key="sk-new")))
    await models.refresh()
    assert models.provider_for("a") is not first
    with pytest.raises(KeyError):
        models.provider_for("b")


async def test_a_qualified_name_is_sent_as_the_source_knows_it(models: Models) -> None:
    provider = ScriptedProvider([reply("ok")])
    models.add_source(source("one", "deep"))
    models.add_source(source("two", "deep", provider=provider))
    await models.refresh()
    await models.provider_for("two/deep").complete(request("two/deep", "low"))
    assert [(r.model, r.effort) for r in provider.requests] == [("deep", "low")]


@pytest.mark.parametrize("api", ["openai_compat", "openai_responses", "anthropic"])
@pytest.mark.parametrize("strength", STRENGTHS)
def test_every_strength_is_sent_as_picked(api: Any, strength: str) -> None:
    provider = build_provider(ModelSource(api=api, base_url="http://one.invalid/v1", api_key="k"))
    model = "claude-opus-5-6" if api == "anthropic" else "some-model"
    body = provider.build_body(request(model, strength))
    sent = {
        "openai_compat": lambda: body["reasoning_effort"],
        "openai_responses": lambda: body["reasoning"]["effort"],
        "anthropic": lambda: body["output_config"]["effort"],
    }
    assert sent[api]() == strength


# ------------------------------------------------------------ the step down


class Picky(ScriptedProvider):
    """Refuses every strength above ``highest``, and ``gap``, like an
    upstream that has fewer of them."""

    def __init__(self, highest: str, status: int = 400, gap: str = "") -> None:
        super().__init__([reply("ok") for _ in range(9)])
        self.highest = highest
        self.gap = gap
        self.status = status
        self.asked: list[str | None] = []

    async def complete(self, request: ModelRequest, on_delta: Any = None) -> Any:
        self.asked.append(request.effort)
        levels = ["", *STRENGTHS]
        effort = request.effort or ""
        if levels.index(effort) > levels.index(self.highest) or (effort and effort == self.gap):
            raise ModelError("bad request", status=self.status, body="unsupported reasoning_effort")
        return await super().complete(request, on_delta)


async def test_a_refused_strength_is_lowered_and_remembered(models: Models, db: Database) -> None:
    provider = Picky("high")
    models.add_source(source("one", "a", "b", provider=provider))
    await models.refresh()
    answer = await models.provider_for("a").complete(request("a", "max"))
    assert answer.message.text == "ok"
    assert provider.asked == ["max", "xhigh", "high"]

    provider.asked.clear()
    await models.provider_for("a").complete(request("a", "max"))
    await models.provider_for("a").complete(request("a", "low"))
    assert provider.asked == ["high", "low"]

    # Another model of the source is tried on its own.
    provider.asked.clear()
    await models.provider_for("b").complete(request("b", "xhigh"))
    assert provider.asked == ["xhigh", "high"]

    again = Models(db)
    again.add_source(source("one", "a", provider=provider))
    await again.start()
    provider.asked.clear()
    await again.provider_for("a").complete(request("a", "max"))
    assert provider.asked == ["high"]
    await again.stop()


async def test_a_refused_strength_does_not_keep_a_higher_one_from_the_model(models: Models) -> None:
    provider = Picky("max", gap="xhigh")
    models.add_source(source("one", "a", provider=provider))
    await models.refresh()
    for wanted in ("xhigh", "max", "xhigh"):
        await models.provider_for("a").complete(request("a", wanted))
    assert provider.asked == ["xhigh", "high", "max", "high"]


async def test_a_refusal_is_tried_again_later(
    models: Models, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Picky("high")
    models.add_source(source("one", "a", provider=provider))
    await models.refresh()
    await models.provider_for("a").complete(request("a", "xhigh"))
    monkeypatch.setattr("prakta.models.facade.REFUSAL_MEMORY", timedelta(0))
    provider.asked.clear()
    provider.highest = "max"
    await models.provider_for("a").complete(request("a", "xhigh"))
    assert provider.asked == ["xhigh"]


async def test_a_model_that_takes_no_strength_still_answers(models: Models) -> None:
    provider = Picky("")
    models.add_source(source("one", "a", provider=provider))
    await models.refresh()
    await models.provider_for("a").complete(request("a", "medium"))
    assert provider.asked == ["medium", "low", None]
    provider.asked.clear()
    await models.provider_for("a").complete(request("a", "medium"))
    assert provider.asked == [None]


async def test_other_failures_are_not_about_the_strength(models: Models) -> None:
    provider = Picky("high", status=503)
    models.add_source(source("one", "a", provider=provider))
    await models.refresh()
    with pytest.raises(ModelError):
        await models.provider_for("a").complete(request("a", "max"))
    assert provider.asked == ["max"]


async def test_one_call_outside_any_conversation(models: Models) -> None:
    provider = ScriptedProvider([reply("a title")])
    models.add_source(source("one", "a", provider=provider))
    await models.refresh()
    assert await models.complete("Name it.", "the text", schema={"type": "object"}) == "a title"
    [sent] = provider.requests
    assert (sent.model, sent.output_schema) == ("a", {"type": "object"})
