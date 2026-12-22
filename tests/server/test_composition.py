"""The composition root builds the whole facade graph without connecting."""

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
