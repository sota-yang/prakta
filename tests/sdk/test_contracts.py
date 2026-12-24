"""Schema validation and SDK dataclass <-> JSON round-trips.

Every unified worker event and every shape must serialise to a document that
validates against schemas/events.schema.json, and decode back to an equal
value. The manifest schema is exercised on the example plugin manifest.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
import yaml

import prakta_sdk as sdk
from prakta_sdk.codec import event_from_json, shape_from_json, to_json

REPO = Path(__file__).resolve().parents[2]
SCHEMAS = REPO / "schemas"


@pytest.fixture(scope="module")
def events_schema() -> dict:
    return json.loads((SCHEMAS / "events.schema.json").read_text())


@pytest.fixture(scope="module")
def plugin_schema() -> dict:
    return json.loads((SCHEMAS / "plugin.schema.json").read_text())


@pytest.fixture(scope="module")
def machine_schema() -> dict:
    return yaml.safe_load((SCHEMAS / "machine.yaml").read_text())


def validate(schema: dict, doc: dict) -> None:
    jsonschema.Draft202012Validator(schema).validate(doc)


# ---------------------------------------------------------------- events

EVENT_SAMPLES = [
    sdk.Said(text="hello", partial=False),
    sdk.Said(text="hel", partial=True),
    sdk.Thought(text="thinking…"),
    sdk.Tool(phase="start", call_id="c1", name="Read", arg={"file_path": "x.py"}),
    sdk.Tool(phase="end", call_id="c1", name="Read", result="print(1)", is_error=False),
    sdk.Asked(
        ask_id="a1",
        kind="question",
        title="Pick color",
        questions=(
            sdk.AskQuestion(
                id="q1",
                question="Which color?",
                options=(sdk.AskOption(label="Red", description="d"),),
            ),
        ),
    ),
    sdk.Asked(ask_id="p1", kind="permission", tool_name="Bash", arg={"command": "git push"}),
    sdk.Usage(
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=50,
        model="claude-x",
    ),
    sdk.Usage(input_tokens=1000, cumulative=True, model="m"),
    sdk.Ended(final_text="done"),
    sdk.Ended(
        failure="quota",
        message="rate limited",
        quota=sdk.QuotaReset(resets_at="2026-12-17T15:00:00Z"),
    ),
    sdk.Ended(failure="auth_expired", message="401"),
    sdk.Ended(failure="interrupted", message="[Request interrupted by user]"),
]


@pytest.mark.parametrize("event", EVENT_SAMPLES, ids=lambda e: type(e).__name__)
def test_event_round_trips_through_schema(events_schema: dict, event: object) -> None:
    jsonschema.Draft202012Validator.check_schema(events_schema)
    doc = to_json(event)
    validator = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/WorkerEvent"},
        resolver=jsonschema.RefResolver.from_schema(events_schema),
    )
    validator.validate(doc)
    decoded = event_from_json(doc)
    assert decoded == event


def test_event_discriminator_tags() -> None:
    for event in EVENT_SAMPLES:
        doc = to_json(event)
        assert doc["type"] in {"said", "thought", "tool", "asked", "usage", "ended"}


# ---------------------------------------------------------------- shapes

SHAPE_SAMPLES = [
    sdk.Rows(
        title="News",
        rows=(
            sdk.Row(
                text="Headline",
                sub="Secondary line under the title",
                aside="14:00",
                href="/sessions/x",
            ),
        ),
    ),
    sdk.Number(value=184, label="万 tokens", delta="+12%"),
    sdk.Markdown(text="# Hi\n\n- a"),
    sdk.Diff(
        base="main",
        head="fix-502",
        files=(sdk.DiffFile(path="a.py", additions=38, deletions=9, patch="@@ -1 +1 @@"),),
    ),
    sdk.FileTree(
        root="/repo",
        nodes=(
            sdk.TreeNode(
                name="src",
                path="src",
                is_dir=True,
                children=(sdk.TreeNode(name="a.py", path="src/a.py"),),
                mark="modified",
            ),
        ),
    ),
    sdk.Url(url="http://127.0.0.1:5173/quota", title="Quota"),
    sdk.Rows(
        rows=(
            sdk.Row(
                "Mail", tone="wait", body="**Hi**", actions=(sdk.Button("send", {"to": "ada"}),)
            ),
        ),
        actions=(sdk.Button("refresh", label="Again"),),
    ),
    sdk.Facts(title="Ada", items=(sdk.Fact("Plan", "Pro", tone="good"),)),
    sdk.Metrics(items=(sdk.Metric("Requests", "184k", delta="+6%"),)),
    sdk.Agenda(items=(sdk.AgendaItem("2026-12-23T10:00:00+08:00", "Standup"),)),
    sdk.Form(action="send", values={"to": "ada", "copies": 2}),
    sdk.Pages(
        pages=(sdk.Page(title="Cover", spots=(sdk.Spot("title", 0.1, 0.2, 0.8, 0.1, text="Q4"),)),)
    ),
]


@pytest.mark.parametrize("shape", SHAPE_SAMPLES, ids=lambda e: type(e).__name__)
def test_shape_round_trips_through_schema(events_schema: dict, shape: object) -> None:
    doc = to_json(shape)
    validator = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/Shape"},
        resolver=jsonschema.RefResolver.from_schema(events_schema),
    )
    validator.validate(doc)
    decoded = shape_from_json(doc)
    assert decoded == shape


def test_file_tree_uses_shared_treenode() -> None:
    assert sdk.FileNode is sdk.TreeNode


# ---------------------------------------------------------------- manifest


BUILT_IN_MANIFESTS = sorted((REPO / "plugins").glob("*/.noeta-plugin/plugin.json"))


@pytest.mark.parametrize("path", BUILT_IN_MANIFESTS, ids=lambda path: path.parent.parent.name)
def test_built_in_plugin_manifests_validate(plugin_schema: dict, path: Path) -> None:
    manifest = json.loads(path.read_text())
    jsonschema.Draft202012Validator(plugin_schema).validate(manifest)
    assert manifest["name"] == path.parent.parent.name
    assert manifest["api"] == sdk.API


@pytest.mark.parametrize("path", BUILT_IN_MANIFESTS, ids=lambda path: path.parent.parent.name)
def test_built_in_plugins_can_be_checked_and_set_up(path: Path) -> None:
    manifest, folder = json.loads(path.read_text()), path.parent.parent
    # A Worker is checked by its own ``check``, an account by its own.
    assert (
        manifest["setup"].get("check")
        or manifest.get("accounts")
        or manifest["brings"].get("workers")
    )
    guide = (folder / manifest["setup"]["guide"]).resolve()
    assert guide.is_relative_to(folder) and guide.read_text("utf-8").startswith("# ")


def test_only_plugins_that_need_nothing_are_on_from_the_start() -> None:
    manifests = [json.loads(path.read_text()) for path in BUILT_IN_MANIFESTS]
    on = {m["name"] for m in manifests if m["enabled_by_default"]}
    assert on == {"memory_tidy", "model_relay", "noeta_worker", "slides"}


def test_manifest_with_settings_and_secrets_validates(plugin_schema: dict) -> None:
    manifest = {
        "name": "news",
        "version": "0.2.2",
        "api": 2,
        "ui_api": 2,
        "brings": {
            "jobs": ["digest"],
            "channels": [],
            "openers": [
                {"name": "deck", "title": "Slides", "extensions": ["pptx"], "run": "news:deck"}
            ],
        },
        "actions": [
            {
                "name": "send",
                "title": "Send",
                "input": [{"key": "to", "title": "To", "type": "chat", "required": True}],
                "by": ["owner", "bot"],
                "ask": True,
                "run": "news:send",
            }
        ],
        "events": [{"name": "arrived", "title": "Arrived", "data": {"link": "Address"}}],
        "views": [{"name": "top", "title": "Top", "places": ["home", "side"], "run": "news:top"}],
        "settings": [
            {"key": "bot", "title": "Bot", "type": "bot", "scope": "bot"},
            {"key": "projects", "title": "Projects", "type": "list", "of": "project"},
            {"key": "hour", "title": "Hour", "type": "number", "default": 9},
            {
                "key": "mode",
                "title": "Mode",
                "type": "choice",
                "options": [{"value": "a", "label": "A"}],
                "default": "a",
            },
            {"key": "notes", "title": "Notes", "type": "text"},
            {"key": "on", "title": "On", "type": "boolean", "default": True},
        ],
        "secrets": [{"key": "NEWS_API_KEY", "title": "API key"}],
    }
    jsonschema.Draft202012Validator(plugin_schema).validate(manifest)


def test_manifest_choice_requires_options(plugin_schema: dict) -> None:
    bad = {
        "name": "x",
        "version": "1",
        "api": 2,
        "settings": [{"key": "m", "title": "M", "type": "choice"}],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(plugin_schema).validate(bad)


# ------------------------------------------------------------- machine yaml


def _machine_validator(machine_schema: dict, def_name: str) -> jsonschema.Draft202012Validator:
    jsonschema.Draft202012Validator.check_schema(machine_schema)
    return jsonschema.Draft202012Validator(
        {"$ref": f"#/$defs/{def_name}"},
        resolver=jsonschema.RefResolver.from_schema(machine_schema),
    )


def test_machine_schema_parses_and_hello_validates(machine_schema: dict) -> None:
    assert machine_schema["$id"].endswith("machine.yaml")

    hello = {
        "kind": "hello",
        "protocol": 1,
        "token": "k7f2-9qxd-secret",
        "info": {"daemon_version": "0.0.0", "os": "linux", "home": "/home/u"},
    }
    _machine_validator(machine_schema, "Hello").validate(hello)

    spawn = {
        "kind": "request",
        "id": "r1",
        "method": "process.spawn",
        "params": {"argv": ["echo", "hi"], "cwd": "/tmp"},
    }
    _machine_validator(machine_schema, "Request").validate(spawn)
    _machine_validator(machine_schema, "SpawnParams").validate(spawn["params"])

    output = {
        "process_id": "p1",
        "subscription": "s1",
        "stream": "stdout",
        "first_no": 1,
        "lines": ["hello"],
    }
    _machine_validator(machine_schema, "ProcessOutputEvent").validate(output)

    # The envelope wraps the payload with kind/event discriminators.
    envelope = {"kind": "event", "event": "process.output", **output}
    event_enum = machine_schema["$defs"]["Event"]["properties"]["event"]["enum"]
    assert "process.output" in event_enum
    assert envelope["event"] in event_enum


def test_machine_schema_covers_required_methods(machine_schema: dict) -> None:
    methods = machine_schema["$defs"]["Request"]["properties"]["method"]["enum"]
    required = {
        "process.spawn",
        "process.write",
        "process.close_stdin",
        "process.stop",
        "process.wait",
        "process.reattach",
        "file.read",
        "file.write",
        "file.list",
        "file.exists",
        "git.run",
        "pty.open",
        "pty.input",
        "pty.resize",
        "pty.close",
    }
    assert required <= set(methods)
