"""Contract gates: api.yaml is valid OpenAPI 3.1 and says what every operation needs."""

from __future__ import annotations

import pytest
import yaml
from openapi_spec_validator import validate as validate_openapi

from tests.spec.contract import API_PATH, assert_matches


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


def test_assert_matches_accepts_a_right_body_and_names_the_operation_of_a_wrong_one() -> None:
    assert_matches("getHealth", 200, {"ok": True})
    with pytest.raises(AssertionError, match="getTree"):
        assert_matches("getTree", 200, {"unexpected": True})
