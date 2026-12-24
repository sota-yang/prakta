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

#: Parts an installed package names as entry points and a plugin directory
#: as ``module:attr`` under ``brings``.
KINDS = ("channels", "workers", "jobs", "extensions")
#: Parts every plugin declares in its manifest, each entry with the ``run``
#: target of an async function: manifest key -> whether it sits in ``brings``.
DECLARED = {"actions": False, "views": False, "models": True, "openers": True}

#: Entry-point group -> contribution kind. Channels and extensions use
#: noeta's own groups so noeta's machinery discovers them too. The empty kind
#: marks a package that only declares.
GROUPS = {
    prakta_sdk.ENTRY_PLUGINS: "",
    prakta_sdk.ENTRY_WORKERS: "workers",
    prakta_sdk.ENTRY_JOBS: "jobs",
    prakta_sdk.ENTRY_CHANNELS: "channels",
    "noeta.plugins": "extensions",
}

#: Kinds only Prakta defines; a package bringing one of them is a Prakta plugin.
PRAKTA_KINDS = frozenset({"", "workers", "jobs"})

#: The plugins page groups (``PluginKind`` in ``schemas/api.yaml``), in order.
PLUGIN_KINDS = ("channel", "worker", "connection", "capability")

#: What a plugin's parts are called where the owner reads them.
LABELS = {
    "channels": "渠道",
    "workers": "编码 Agent",
    "models": "模型",
    "actions": "操作",
    "events": "触发事件",
    "views": "视图",
    "openers": "文件预览",
    "jobs": "定时任务",
    "skills": "技能",
    "extensions": "Bot 的工具",
    "agents": "Bot",
    "commands": "命令",
    "mcp": "MCP",
}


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


#: What an author changes to move a plugin from API 1.
_API_CHANGES = (
    ". Cards and panels are now entries of the manifest's `views`, each with its `places` and a "
    "`run` function that returns a shape; declare actions and events beside them, then set "
    '"api": 2'
)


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


def entries(manifest: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """The declared ``actions``, ``events``, ``views``, ``models`` or
    ``openers``; anything malformed reads as absent."""
    home: Any = manifest.get("brings") if DECLARED.get(kind) else manifest
    values = home.get(kind) if isinstance(home, dict) else None
    if not isinstance(values, list):
        return []
    return [v for v in values if isinstance(v, dict) and isinstance(v.get("name"), str)]


def _repeated_names(manifest: dict[str, Any]) -> list[str]:
    out = []
    for kind in (*DECLARED, "events", "accounts"):
        seen: set[str] = set()
        for entry in accounts(manifest) if kind == "accounts" else entries(manifest, kind):
            if entry["name"] in seen:
                out.append(f"{kind}: {entry['name']!r} is declared twice")
            seen.add(entry["name"])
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
    found += _repeated_names(manifest)
    found += [
        f'{kind}: write it inside "brings"'
        for kind in (*KINDS, *(k for k, inside in DECLARED.items() if inside))
        if kind in manifest
    ]
    api = manifest.get("api")
    if _integer(api) and api != prakta_sdk.API:
        what = _API_CHANGES if api == 1 else ""
        # The version is the reason; schema complaints about parts it renamed
        # would only bury it.
        found = [
            f"api: the plugin targets plugin API {api}; "
            f"this Prakta runs plugin API {prakta_sdk.API}{what}"
        ]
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
    if any(entries(manifest, kind) for kind in ("actions", "views", "models")):
        return "connection"
    return "capability"


def page_copy(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the plugin's page says in the author's words. A market listing is
    not validated, so anything malformed reads as absent."""
    out: dict[str, Any] = {}
    for key in ("examples", "abilities", "limits"):
        items = manifest.get(key)
        out[key] = [t for t in items if isinstance(t, str)] if isinstance(items, list) else []
    out["opens"] = sorted(
        {
            ext
            for opener in entries(manifest, "openers")
            for ext in (opener.get("extensions") or [])
            if isinstance(ext, str)
        }
    )
    return out


def included(manifest: dict[str, Any]) -> bool:
    """Whether it is on from its first install, because it needs no account."""
    return manifest.get("enabled_by_default", True) is not False


def _setup(manifest: dict[str, Any], key: str) -> str:
    setup = manifest.get("setup")
    value = setup.get(key) if isinstance(setup, dict) else None
    return value if isinstance(value, str) else ""


def check_target(manifest: dict[str, Any]) -> str:
    """``module:attr`` of what tells whether the plugin works, or ``""``."""
    return _setup(manifest, "check")


def accounts(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The accounts the plugin signs in to."""
    values = manifest.get("accounts")
    return [
        v
        for v in (values if isinstance(values, list) else [])
        if isinstance(v, dict)
        and all(isinstance(v.get(k), str) for k in ("name", "title", "check", "sign_in"))
    ]


def guide_file(manifest: dict[str, Any]) -> str:
    """The Markdown file the main Bot sets the plugin up by, or ``""``."""
    return _setup(manifest, "guide")


def _fields(values: Any) -> list[dict[str, Any]]:
    """Each with a key and a title; anything malformed reads as absent."""
    fields = values if isinstance(values, list) else []
    out = []
    for field in fields:
        if not isinstance(field, dict) or not isinstance(field.get("key"), str):
            continue
        if not isinstance(field.get("title"), str):
            field = {**field, "title": field["key"]}
        if "options" in field:
            options = field["options"] if isinstance(field["options"], list) else []
            field = {**field, "options": [o for o in options if isinstance(o, dict)]}
        out.append(field)
    return out


def setting_fields(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"type": "string", **f} for f in _fields(manifest.get("settings"))]


def secret_fields(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return _fields(manifest.get("secrets"))
