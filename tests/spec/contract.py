"""Shared API-contract assertions.

Server tests call :func:`assert_matches` on real responses::

    from tests.spec.contract import assert_matches

    response = await client.post("/api/asks/a502/answer", json={"option_index": 0})
    assert_matches("answerAsk", response.status_code, response.json())

The OpenAPI document is loaded from ``schemas/api.yaml``; relative references to
``schemas/events.schema.json`` are rewritten onto canonical URIs and registered
with a ``referencing`` registry so validation works fully offline.
"""

from __future__ import annotations

import copy
import json
from functools import cache
from pathlib import Path
from typing import Any

import jsonschema
import yaml
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = REPO_ROOT / "schemas"
API_PATH = SCHEMAS_DIR / "api.yaml"
EVENTS_PATH = SCHEMAS_DIR / "events.schema.json"

API_URI = "https://prakta.local/schemas/api.yaml"
EVENTS_URI = "https://prakta.local/schemas/events.schema.json"


@cache
def load_api_spec() -> dict[str, Any]:
    """The parsed document, shared by every caller: do not change it."""
    return yaml.safe_load(API_PATH.read_text())


def _rewrite_external_refs(node: Any) -> None:
    """Point relative `schemas/events.schema.json#...` refs at canonical URIs."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "$ref" and isinstance(value, str) and value.startswith("schemas/"):
                node[key] = EVENTS_URI + value[len("schemas/events.schema.json") :]
            else:
                _rewrite_external_refs(value)
    elif isinstance(node, list):
        for item in node:
            _rewrite_external_refs(item)


@cache
def build_registry() -> Registry:
    api = copy.deepcopy(load_api_spec())
    _rewrite_external_refs(api)
    events = json.loads(EVENTS_PATH.read_text())
    return Registry().with_resources(
        [
            (API_URI, Resource.from_contents(api, default_specification=DRAFT202012)),
            (EVENTS_URI, Resource.from_contents(events, default_specification=DRAFT202012)),
        ]
    )


def _find_operation(operation_id: str) -> tuple[str, str, dict[str, Any]]:
    spec = load_api_spec()
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if isinstance(operation, dict) and operation.get("operationId") == operation_id:
                return path, method, operation
    raise KeyError(f"unknown operationId {operation_id!r}")


def response_pointer(operation_id: str, status: int | str = 200) -> str:
    """JSON Pointer fragment to the operation's application/json response schema."""
    path, method, operation = _find_operation(operation_id)
    responses = operation.get("responses", {})
    key = str(status)
    if key not in responses:
        # Pick the first documented 2xx response for success-callers.
        if key.startswith("2"):
            candidates = sorted(k for k in responses if k.startswith("2"))
            if not candidates:
                raise KeyError(f"{operation_id} documents no 2xx response")
            key = candidates[0]
        else:
            raise KeyError(f"{operation_id} has no response for status {status}")
    if "content" not in responses[key] or "application/json" not in responses[key]["content"]:
        raise KeyError(f"{operation_id} status {key} has no JSON response")
    escaped_path = path.replace("~", "~0").replace("/", "~1")
    return f"#/paths/{escaped_path}/{method}/responses/{key}/content/application~1json/schema"


def operation_schema(operation_id: str, status: int | str = 200) -> dict[str, Any]:
    """Return the response schema object (with internal `#/...` refs intact)."""
    pointer = response_pointer(operation_id, status)
    # Resolve via the loaded document for callers that want the raw schema.
    node: Any = load_api_spec()
    for segment in pointer.lstrip("#/").split("/"):
        segment = segment.replace("~1", "/").replace("~0", "~")
        node = node[segment]
    return node


def validate(instance: Any, schema: dict[str, Any]) -> None:
    """Validate `instance` against an explicit schema with the shared registry."""
    validator = jsonschema.Draft202012Validator(schema, registry=build_registry())
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        path = ".".join(str(p) for p in first.absolute_path) or "<root>"
        raise AssertionError(
            f"contract mismatch at {path}: {first.message} ({len(errors)} error(s) total)"
        )


def assert_matches(operation_id: str, status: int, body: Any) -> None:
    """Assert a real server response body matches the operation's response schema."""
    ref = {"$ref": API_URI + response_pointer(operation_id, status)}
    validator = jsonschema.Draft202012Validator(ref, registry=build_registry())
    errors = sorted(validator.iter_errors(body), key=lambda e: list(e.path))
    if errors:
        lines = []
        for error in errors[:10]:
            path = ".".join(str(p) for p in error.absolute_path) or "<root>"
            lines.append(f"  - {path}: {error.message}")
        first = errors[0]
        path = ".".join(str(p) for p in first.absolute_path) or "<root>"
        raise AssertionError(
            f"{operation_id} response status {status} violates the contract at {path}: "
            f"{first.message}\n" + "\n".join(lines)
        )
