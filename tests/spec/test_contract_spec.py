"""Contract gates: api.yaml is valid OpenAPI 3.1 and every example validates."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import jsonschema
import pytest
import yaml
from openapi_spec_validator import validate as validate_openapi

from tests.spec.contract import (
    API_PATH,
    API_URI,
    build_registry,
    response_pointer,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "schemas" / "examples"
LIVE_DIR = EXAMPLES_DIR / "live"


@functools.cache
def registry():
    return build_registry()


@functools.cache
def operation_validator(operation_id: str, status: int = 200):
    ref = {"$ref": API_URI + response_pointer(operation_id, status)}
    return jsonschema.Draft202012Validator(ref, registry=registry())


@functools.cache
def component_validator(name: str):
    ref = {"$ref": f"{API_URI}#/components/schemas/{name}"}
    return jsonschema.Draft202012Validator(ref, registry=registry())


def test_api_yaml_is_valid_openapi_3_1() -> None:
    spec = yaml.safe_load(API_PATH.read_text())
    assert spec["openapi"].startswith("3.1.")
    # base_uri lets the validator resolve the sibling events.schema.json ref.
    validate_openapi(spec, base_uri=API_PATH.resolve().as_uri())


def test_every_operation_has_an_operation_id() -> None:
    spec = yaml.safe_load(API_PATH.read_text())
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method in {"get", "post", "put", "patch", "delete"}:
                assert operation.get("operationId"), f"{method} {path} lacks operationId"


def test_every_operation_documents_401_except_auth_probe() -> None:
    spec = yaml.safe_load(API_PATH.read_text())
    # Auth endpoints are themselves unauthenticated (login exchanges the token), and the
    # health probe is an open readiness poll for supervisors; every other operation carries 401.
    open_paths = {"/api/auth/login", "/api/auth/logout", "/api/auth/session", "/api/health"}
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            if path in open_paths:
                continue
            assert "401" in operation.get("responses", {}), f"{method} {path} has no 401"


def test_auth_endpoints_are_open() -> None:
    spec = yaml.safe_load(API_PATH.read_text())
    for path in ("/api/auth/login", "/api/auth/logout", "/api/auth/session"):
        for method, operation in spec["paths"][path].items():
            if method in {"get", "post"}:
                assert operation.get("security") == [], f"{path} must be reachable unauthenticated"


def test_health_probe_is_open() -> None:
    spec = yaml.safe_load(API_PATH.read_text())
    health = spec["paths"]["/api/health"]["get"]
    assert health.get("security") == [], "/api/health must stay reachable without a token"
    assert "401" not in health.get("responses", {}), "the open health probe documents no 401"


def _example_operation_files() -> list[Path]:
    return sorted(p for p in EXAMPLES_DIR.glob("*.json") if p.name != "manifest.json")


@pytest.mark.parametrize("path", _example_operation_files(), ids=lambda p: p.name)
def test_operation_examples_validate(path: Path) -> None:
    data = json.loads(path.read_text())
    operation_id = path.name.removesuffix(".json").split("__", 1)[0]
    errors = sorted(operation_validator(operation_id).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        lines = [
            f"  - {'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in errors[:15]
        ]
        pytest.fail(
            f"{path.name} does not match {operation_id} 200 schema ({len(errors)} errors):\n"
            + "\n".join(lines)
        )


@pytest.mark.parametrize("path", sorted(LIVE_DIR.glob("*.json")), ids=lambda p: p.name)
def test_live_frame_examples_validate(path: Path) -> None:
    data = json.loads(path.read_text())
    schema_name = "LiveClientMessage" if "Client" in path.stem else "LiveServerMessage"
    errors = list(component_validator(schema_name).iter_errors(data))
    assert not errors, [f"{e.message} at {list(e.absolute_path)}" for e in errors]


def test_assert_matches_helper_accepts_example() -> None:
    # The helper later server tests call on real responses; prove it on a fixture.
    from tests.spec.contract import assert_matches

    body = json.loads((EXAMPLES_DIR / "getTree.json").read_text())
    assert_matches("getTree", 200, body)


def test_assert_matches_helper_rejects_bad_body() -> None:
    from tests.spec.contract import assert_matches

    with pytest.raises(AssertionError, match="getTree"):
        assert_matches("getTree", 200, {"unexpected": True})


def test_manifest_lists_every_example() -> None:
    manifest = json.loads((EXAMPLES_DIR / "manifest.json").read_text())
    listed = {entry["file"] for entry in manifest["examples"]}
    on_disk = {
        str(p.relative_to(EXAMPLES_DIR))
        for p in EXAMPLES_DIR.rglob("*.json")
        if p.name != "manifest.json"
    }
    assert listed == on_disk
