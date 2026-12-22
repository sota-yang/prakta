"""Every operationId in ``schemas/api.yaml`` has exactly the route the spec
names, and every concrete HTTP route is documented by an operation.

This is the static half of the API conformance gate; the traffic half lives
in ``test_routes_conformance.py``.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
import yaml
from starlette.routing import Mount, Route, WebSocketRoute

from prakta.app import build_container

REPO_ROOT = __import__("pathlib").Path(__file__).resolve().parents[3]
SPEC = yaml.safe_load((REPO_ROOT / "schemas" / "api.yaml").read_text())

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
HTTP_METHODS_UPPER = {m.upper() for m in HTTP_METHODS}


def _spec_operations() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for path, item in SPEC["paths"].items():
        for method, operation in item.items():
            if method in HTTP_METHODS and isinstance(operation, dict):
                out[str(operation["operationId"])] = (method.upper(), path)
    return out


def _compile_template(path: str) -> re.Pattern[str]:
    pattern = re.sub(r"\{[^}]+\}", r"[^/]+", path)
    return re.compile("^" + pattern + "$")


def _app_http_routes(app: Any) -> list[tuple[str, str]]:
    """``(method, path-template)`` for every Route (Mounts expanded once)."""
    found: list[tuple[str, str]] = []

    def walk(routes: list[Any], prefix: str = "") -> None:
        for route in routes:
            if isinstance(route, Route):
                path = prefix + route.path
                for method in route.methods or set():
                    if method in HTTP_METHODS_UPPER:
                        found.append((method, path))
            elif isinstance(route, Mount):
                walk(route.routes, prefix + route.path)
            elif isinstance(route, WebSocketRoute):
                continue

    walk(app.routes)
    return found


@pytest.fixture(scope="module")
def app() -> Any:
    # Construction only: no connections are opened, so the DSN is irrelevant.
    container = build_container("postgresql://postgres@127.0.0.1:55499/unused")
    return container.api.create_app()


def test_every_operation_id_has_a_matching_route(app: Any) -> None:
    routes = _app_http_routes(app)
    ws_paths = {getattr(r, "path", None) for r in app.routes if isinstance(r, WebSocketRoute)}
    missing: list[str] = []
    for operation_id, (method, path) in _spec_operations().items():
        if operation_id == "liveStream":
            assert path in ws_paths, "liveStream must be a WebSocketRoute"
            continue
        template = _compile_template(path)
        if not any(
            rm == method and template.match(rp.replace("{path:path}", "{path}"))
            for rm, rp in routes
        ):
            missing.append(f"{method} {path} ({operation_id})")
    assert not missing, "operations without a route:\n" + "\n".join(missing)


def test_every_api_http_route_has_an_operation_id(app: Any) -> None:
    operations = _spec_operations()
    undocumented: list[str] = []
    for method, path in _app_http_routes(app):
        if not path.startswith("/api/"):
            continue
        # Starlette path converters ({x:path}) and the spec's {x} differ.
        normalized = re.sub(r"\{([^}:]+)(?::[^}]+)?\}", r"{\1}", path)
        match = None
        for _oid, (omethod, opath) in operations.items():
            if omethod == method and _compile_template(opath).match(normalized):
                match = opath
                break
        if match is None:
            undocumented.append(f"{method} {path}")
    assert not undocumented, "routes without an operationId:\n" + "\n".join(undocumented)


def test_live_and_daemon_sockets_are_mounted(app: Any) -> None:
    paths = {getattr(route, "path", None) for route in app.routes}
    assert "/api/live" in paths
    assert "/machine/ws" in paths
