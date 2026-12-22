"""Providers and models CRUD, default resolution and noeta provider construction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from noeta.testing import ScriptedProvider

from prakta.auth import Auth
from prakta.db import Database
from prakta.models import CatalogModel, Models
from tests.spec.contract import assert_matches


@pytest.fixture
def secrets_path(tmp_path: Path) -> Path:
    return tmp_path / "secrets.json"


@pytest.fixture
async def models(db: Database, secrets_path: Path) -> Models:
    models = Models(db, Auth(db, secrets_path=secrets_path))
    await models.start()
    return models


async def add_deepseek(models: Models, **extra: Any) -> dict[str, Any]:
    return await models.create_provider(
        {
            "name": "DeepSeek",
            "endpoint": "https://api.deepseek.example/v1",
            "api_key": "sk-deepseek-secret-41f",
            "models": ["deepseek-v4.1-flash"],
            **extra,
        }
    )


async def test_create_provider_keeps_the_key_in_the_secrets_file(
    models: Models, db: Database, secrets_path: Path
) -> None:
    provider = await add_deepseek(models)

    assert provider == {
        "id": "deepseek",
        "name": "DeepSeek",
        "kind": "openai_compat",
        "endpoint": "https://api.deepseek.example/v1",
        "key_masked": "sk-…41f",
        "enabled": True,
        "status": "unknown",
        "status_text": "",
        "models": ["deepseek-v4.1-flash"],
        "model_count": 1,
    }
    assert_matches("createProvider", 201, provider)
    assert json.loads(secrets_path.read_text())["providers"] == {
        "deepseek": "sk-deepseek-secret-41f"
    }
    async with db.transaction() as conn:
        row = await (
            await conn.execute("SELECT secret_key, settings::text FROM prakta.providers")
        ).fetchone()
    assert row is not None
    assert row[0] == "deepseek"
    assert "sk-deepseek" not in row[1]

    second = await models.create_provider({"name": "DeepSeek", "kind": "anthropic"})
    assert second["id"] == "deepseek-2"
    assert second["key_masked"] is None
    named_in_chinese = await models.create_provider(
        {"name": "中转站", "endpoint": "http://relay.example/v1"}
    )
    assert named_in_chinese["id"] == "provider"
    assert_matches("listProviders", 200, {"items": await models.list_providers()})


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": "  "},
        {"name": "x", "kind": "gemini"},
        {"name": "x", "kind": "openai_compat"},
        {"name": "x", "endpoint": "ftp://example/v1"},
        {"name": "x", "kind": "openai_responses", "endpoint": "https://e.example/v1/responses"},
        {"name": "x", "kind": "anthropic", "models": "claude"},
        {"name": "x", "kind": "scripted"},
    ],
)
async def test_invalid_providers_are_refused(models: Models, body: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        await models.create_provider(body)
    assert await models.list_providers() == []


async def test_update_provider(models: Models, secrets_path: Path) -> None:
    await add_deepseek(models)

    updated = await models.update_provider(
        "deepseek",
        {
            "name": "DeepSeek API",
            "endpoint": "https://other.example/v1",
            "enabled": False,
            "models": ["deepseek-chat", "deepseek-reasoner"],
        },
    )
    assert updated["name"] == "DeepSeek API"
    assert updated["endpoint"] == "https://other.example/v1"
    assert updated["enabled"] is False
    assert updated["models"] == ["deepseek-chat", "deepseek-reasoner"]
    assert updated["key_masked"] == "sk-…41f"
    assert_matches("updateProvider", 200, updated)

    rekeyed = await models.update_provider("deepseek", {"api_key": "sk-new-key-0000abc"})
    assert rekeyed["key_masked"] == "sk-…abc"
    removed = await models.update_provider("deepseek", {"api_key": ""})
    assert removed["key_masked"] is None
    assert json.loads(secrets_path.read_text())["providers"] == {}

    with pytest.raises(KeyError):
        await models.update_provider("missing", {"name": "x"})
    with pytest.raises(ValueError):
        await models.update_provider("deepseek", {"endpoint": ""})


async def test_delete_provider_removes_its_models_and_key(
    models: Models, secrets_path: Path
) -> None:
    await add_deepseek(models)
    await models.delete_provider("deepseek")

    assert await models.list_providers() == []
    assert await models.list_models(enabled_only=False) == []
    assert json.loads(secrets_path.read_text())["providers"] == {}
    with pytest.raises(KeyError):
        await models.delete_provider("deepseek")


async def test_model_crud(models: Models) -> None:
    await add_deepseek(models)
    model = await models.upsert_model(
        "deepseek-v4.1-flash",
        provider_id="deepseek",
        name="DeepSeek Flash",
        efforts=["high", "low"],
        context_window=128_000,
    )
    assert model == CatalogModel(
        id="deepseek-v4.1-flash",
        provider_id="deepseek",
        name="DeepSeek Flash",
        efforts=("low", "high"),
        context_window=128_000,
    )
    await models.upsert_model("deepseek-old", provider_id="deepseek", enabled=False)
    assert [m.id for m in await models.list_models()] == ["deepseek-v4.1-flash"]
    assert len(await models.list_models(enabled_only=False)) == 2

    with pytest.raises(ValueError):
        await models.upsert_model("m", provider_id="missing")
    with pytest.raises(ValueError):
        await models.upsert_model("m", provider_id="deepseek", efforts=["max"])

    await models.delete_model("deepseek-old")
    with pytest.raises(KeyError):
        await models.delete_model("deepseek-old")


async def test_default_model_resolution(models: Models) -> None:
    with pytest.raises(LookupError):
        await models.default_model()
    assert (await models.config())["default_model"] == ""

    await add_deepseek(models)
    await models.create_provider(
        {"name": "Anthropic", "kind": "anthropic", "api_key": "sk-ant-0123456789"}
    )
    await models.upsert_model("claude-opus-5-5", provider_id="anthropic")
    assert await models.default_model() == "deepseek-v4.1-flash"

    await models.set_default_model("claude-opus-5-5")
    assert await models.default_model() == "claude-opus-5-5"
    await models.set_default_model("deepseek-v4.1-flash")
    assert await models.default_model() == "deepseek-v4.1-flash"
    assert [m.id for m in await models.list_models() if m.is_default] == ["deepseek-v4.1-flash"]

    assert await models.resolve_model("claude-opus-5-5") == "claude-opus-5-5"
    assert await models.resolve_model(None) == "deepseek-v4.1-flash"
    assert await models.resolve_model("inherit") == "deepseek-v4.1-flash"

    with pytest.raises(KeyError):
        await models.set_default_model("unknown-model")
    await models.update_provider("deepseek", {"enabled": False})
    assert await models.default_model() == "claude-opus-5-5"
    with pytest.raises(KeyError):
        await models.set_default_model("deepseek-v4.1-flash")


async def test_models_config(models: Models) -> None:
    await add_deepseek(models)
    await models.upsert_model(
        "deepseek-v4.1-flash", provider_id="deepseek", efforts=["low", "medium", "high"]
    )
    config = await models.config({"cc": ["claude-opus-5-5"], "codex": ["默认"]})

    assert config["default_model"] == "deepseek-v4.1-flash"
    assert config["agent_model_choices"] == ["deepseek-v4.1-flash"]
    assert config["worker_model_choices"] == {"cc": ["claude-opus-5-5"], "codex": ["默认"]}
    assert config["effort_choices"] == ["low", "medium", "high"]
    assert [p["id"] for p in config["providers"]] == ["deepseek"]
    assert_matches("getModels", 200, config)


async def test_provider_for_builds_noeta_providers_without_network(
    models: Models, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    await add_deepseek(models)
    await models.create_provider(
        {"name": "Anthropic", "kind": "anthropic", "api_key": "sk-ant-0123456789"}
    )
    await models.upsert_model("claude-opus-5-5", provider_id="anthropic")

    compat = models.provider_for("deepseek-v4.1-flash")
    anthropic = models.provider_for("claude-opus-5-5")
    assert compat.family == "openai_compat"
    assert anthropic.family == "anthropic"
    assert models.provider_for("deepseek-v4.1-flash") is compat

    await models.update_provider("deepseek", {"api_key": "sk-rotated-key-999"})
    assert models.provider_for("deepseek-v4.1-flash") is not compat

    with pytest.raises(KeyError):
        models.provider_for("not-in-catalog")
    await models.update_provider("anthropic", {"enabled": False})
    with pytest.raises(KeyError):
        models.provider_for("claude-opus-5-5")
    await models.stop()


async def test_registered_factories_serve_scripted_providers(models: Models) -> None:
    scripted = ScriptedProvider()
    seen: list[dict[str, Any]] = []

    def factory(**kw: Any) -> ScriptedProvider:
        seen.append(kw)
        return scripted

    models.register_provider_factory("scripted", factory)
    await models.create_provider({"name": "Demo", "kind": "scripted", "models": ["demo-model"]})

    assert models.provider_for("demo-model") is scripted
    assert seen == [{"base_url": None, "api_key": None}]
    with pytest.raises(ValueError):
        models.register_provider_factory("anthropic", factory)


async def test_route_never_carries_the_key(models: Models) -> None:
    await add_deepseek(models)
    await models.upsert_model("deepseek-v4.1-flash", provider_id="deepseek", context_window=64_000)
    assert models.route("deepseek-v4.1-flash") == {
        "model": "deepseek-v4.1-flash",
        "provider": "deepseek",
        "context_window": 64_000,
    }
    assert models.route("unknown") is None


async def test_failures_and_successes_set_the_provider_status(models: Models) -> None:
    await add_deepseek(models)
    await models.record_failure("deepseek-v4.1-flash", "upstream timed out", 504)
    provider = await models.get_provider("deepseek")
    assert (provider["status"], provider["status_text"]) == ("error", "504: upstream timed out")

    await models.record_success("deepseek-v4.1-flash")
    provider = await models.get_provider("deepseek")
    assert (provider["status"], provider["status_text"]) == ("ok", "")


async def test_provider_for_needs_start(db: Database, secrets_path: Path) -> None:
    with pytest.raises(RuntimeError):
        Models(db, Auth(db, secrets_path=secrets_path)).provider_for("x")
