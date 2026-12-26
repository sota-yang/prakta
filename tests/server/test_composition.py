"""The composition root builds the whole facade graph without connecting."""

import dataclasses

import pytest

from prakta.app import build_container, create_app


def test_build_container_wires_every_block() -> None:
    container = build_container("postgresql://postgres@127.0.0.1:55499/prakta_test")
    for name in (
        "db",
        "auth",
        "models",
        "live",
        "agents",
        "machines",
        "projects",
        "sessions",
        "things",
        "asks",
        "routing",
        "schedules",
        "usage",
        "plugins",
        "noeta_host",
        "workers",
        "api",
    ):
        assert getattr(container, name) is not None

    # The SDK channel host seam is installed with routing.
    import prakta_sdk

    assert prakta_sdk.get_host() is container.routing
    prakta_sdk.set_host(None)


def test_create_app_has_health_and_live_routes() -> None:
    app = create_app()
    paths = {getattr(route, "path", None) for route in app.routes}
    assert "/api/health" in paths
    assert "/api/live" in paths


async def test_a_block_that_fails_to_stop_is_logged_and_the_others_still_stop(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    container = build_container("postgresql://postgres@127.0.0.1:55499/prakta_test")
    closed: list[str] = []

    async def wedged() -> None:
        raise RuntimeError("the engine is wedged")

    async def close() -> None:
        closed.append("db")

    async def quiet() -> None:
        closed.append("block")

    for field in dataclasses.fields(container):
        if hasattr(block := getattr(container, field.name), "stop"):
            monkeypatch.setattr(block, "stop", quiet)
    monkeypatch.setattr(container.workers, "shutdown", wedged)
    monkeypatch.setattr(container.db, "close", close)

    await container.stop()

    assert closed.count("block") == 11
    assert closed[-1] == "db"
    (logged,) = [r for r in caplog.records if r.name == "prakta.app"]
    assert "wedged" in logged.getMessage()
    assert "the engine is wedged" in str(logged.exc_info)
