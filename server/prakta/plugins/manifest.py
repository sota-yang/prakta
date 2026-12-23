"""Plugin manifests: reading ``.noeta-plugin/plugin.json`` and checking it
against ``schemas/plugin.schema.json`` and this Prakta's API versions."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import jsonschema

import prakta_sdk

MANIFEST = Path(".noeta-plugin") / "plugin.json"

#: The one accepted Python contribution target format, in directories and
#: installed-package manifests alike. Keep the schema's Target pattern in sync.
TARGET = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_][\w.]*$")
BARE_NAME = re.compile(r"^[A-Za-z_][\w.-]*$")

#: Contribution kinds Prakta loads, in the order the plugins page lists them.
KINDS = ("channels", "workers", "panels", "cards", "jobs", "extensions")

#: Entry-point group -> contribution kind. Channels and extensions use
#: noeta's own groups so noeta's machinery discovers them too.
GROUPS = {
    prakta_sdk.ENTRY_WORKERS: "workers",
    prakta_sdk.ENTRY_CARDS: "cards",
    prakta_sdk.ENTRY_PANELS: "panels",
    prakta_sdk.ENTRY_JOBS: "jobs",
    prakta_sdk.ENTRY_CHANNELS: "channels",
    "noeta.plugins": "extensions",
}

#: Kinds only Prakta defines; a package bringing one of them is a Prakta plugin.
PRAKTA_KINDS = frozenset({"workers", "cards", "panels", "jobs"})

#: The plugins page groups (``PluginKind`` in ``schemas/api.yaml``), in order.
PLUGIN_KINDS = ("channel", "worker", "connection", "card", "capability")


def _schema_path() -> Path:
    # Runs from a source checkout: server/prakta/plugins/ -> repo root.
    return Path(__file__).resolve().parents[3] / "schemas" / "plugin.schema.json"


@cache
def _validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(_schema_path().read_text("utf-8"))
    return jsonschema.Draft202012Validator(schema)


def read(root: Path) -> tuple[dict[str, Any] | None, str]:
    """The manifest in ``root`` and ``""``, or ``None`` and why there is none."""
    path = root / MANIFEST
    if not path.is_file():
        return None, f"no {MANIFEST} in {root}"
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{path} is not readable JSON: {exc}"
    if not isinstance(data, dict):
        return None, f"{path} is not a JSON object"
    return data, ""


def _non_target_schema_error(error: jsonschema.ValidationError) -> bool:
    """The custom target check below owns ``module:attr`` wording."""
    path = list(error.absolute_path)
    return not (
        error.validator == "pattern"
        and len(path) == 3
        and path[0] == "brings"
        and path[1] in KINDS
        and isinstance(path[2], int)
    )


def _target_problems(manifest: dict[str, Any]) -> list[str]:
    brings = manifest.get("brings")
    if not isinstance(brings, dict):
        return []
    out = []
    for kind in KINDS:
        values = brings.get(kind, [])
        if not isinstance(values, list):
            continue
        for target in values:
            if isinstance(target, str) and not TARGET.match(target):
                if kind == "channels" and BARE_NAME.match(target):
                    continue
                out.append(f"brings {kind}: {target!r} is not module:attr")
    return out


def problems(manifest: dict[str, Any]) -> list[str]:
    """Everything that keeps the plugin from loading, each naming what differs."""
    found = [
        f"manifest {'/'.join(str(p) for p in error.absolute_path) or '(top level)'}: "
        f"{error.message}"
        for error in sorted(_validator().iter_errors(manifest), key=lambda e: list(e.path))
        if _non_target_schema_error(error)
    ]
    found += _target_problems(manifest)
    api = manifest.get("api")
    if _integer(api) and api != prakta_sdk.API:
        found.append(
            f"api: the plugin targets plugin API {api}; "
            f"this Prakta runs plugin API {prakta_sdk.API}"
        )
    ui_api = manifest.get("ui_api")
    if _integer(ui_api) and ui_api != prakta_sdk.UI_API:
        found.append(
            f"ui_api: the plugin targets UI API {ui_api}; "
            f"this Prakta's shell runs UI API {prakta_sdk.UI_API}"
        )
    return found


def _integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def plugin_kind(manifest: dict[str, Any], brings: dict[str, list[str]]) -> str:
    """The plugins page group: the manifest's ``kind``, else derived from
    what it brings."""
    declared = manifest.get("kind")
    if declared in PLUGIN_KINDS:
        return str(declared)
    if brings.get("channels"):
        return "channel"
    if brings.get("workers"):
        return "worker"
    if brings.get("panels"):
        return "connection"
    if brings.get("cards"):
        return "card"
    return "capability"


def page_copy(manifest: dict[str, Any], name: str) -> dict[str, Any]:
    """What the plugin's page says in the author's words. A market listing is
    not validated, so anything malformed reads as absent."""
    service = manifest.get("service")
    out: dict[str, Any] = {"service": service if isinstance(service, str) and service else name}
    for key in ("examples", "abilities", "limits"):
        items = manifest.get(key)
        out[key] = [t for t in items if isinstance(t, str)] if isinstance(items, list) else []
    return out


def setting_fields(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    fields = manifest.get("settings")
    return [f for f in fields if isinstance(f, dict)] if isinstance(fields, list) else []


def secret_fields(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    fields = manifest.get("secrets")
    return [f for f in fields if isinstance(f, dict)] if isinstance(fields, list) else []
