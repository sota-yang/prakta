"""Typed plugin settings declared in the manifest (Decision 26)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from . import manifest as mf

#: The value a setting without a ``default`` resolves to.
_EMPTY: dict[str, Any] = {
    "string": "",
    "text": "",
    "boolean": False,
    **dict.fromkeys(("bot", "project", "machine", "model", "chat", "time"), ""),
}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class InvalidSettings(ValueError):
    """Values that do not fit the manifest; ``errors`` maps key -> why."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def resolve(manifest: dict[str, Any], stored: Mapping[str, Any]) -> dict[str, Any]:
    """Manifest defaults with stored values laid over them."""
    return {
        str(f.get("key")): stored[str(f.get("key"))] if str(f.get("key")) in stored else _empty(f)
        for f in mf.setting_fields(manifest)
    }


def _empty(field: dict[str, Any]) -> Any:
    if "default" in field:
        return field["default"]
    return [] if field.get("type") == "list" else _EMPTY.get(str(field.get("type")))


def check_input(fields: Iterable[dict[str, Any]], values: Mapping[str, Any]) -> dict[str, Any]:
    """An action's input with defaults filled in; raises
    :class:`InvalidSettings` for unknown, missing or ill-typed values."""
    known = {str(f.get("key")): f for f in fields}
    errors = {key: "is not an input of this action" for key in values if key not in known}
    out: dict[str, Any] = {}
    for key, field in known.items():
        value = values.get(key)
        if value in (None, ""):
            value = _empty(field)
            if field.get("required") and value in (None, "", []):
                errors[key] = "is required"
            out[key] = value
            continue
        problem = _check(field, value)
        if problem:
            errors[key] = problem
        out[key] = value
    if errors:
        raise InvalidSettings(errors)
    return out


def _check(field: dict[str, Any], value: Any) -> str:
    kind = field.get("type")
    if kind in ("string", "text"):
        return "" if isinstance(value, str) else "must be text"
    if kind in ("bot", "project", "machine", "model", "chat"):
        return "" if isinstance(value, str) else f"must be the id of a {kind}"
    if kind == "time":
        ok = isinstance(value, str) and (not value or _TIME.match(value))
        return "" if ok else "must be a time like 08:30"
    if kind == "list":
        ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        return "" if ok else "must be a list of texts"
    if kind == "number":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        return "" if ok else "must be a number"
    if kind == "boolean":
        return "" if isinstance(value, bool) else "must be true or false"
    if kind == "choice":
        options = [o.get("value") for o in field.get("options") or [] if isinstance(o, dict)]
        return "" if value in options else f"must be one of {options}"
    return f"has an unknown type {kind!r}"


def split(
    manifest: dict[str, Any], values: Mapping[str, Any], *, for_bot: bool = False
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a settings write; returns (settings, secrets). ``for_bot``
    takes only the fields a Bot has its own value of.

    A ``None`` setting resets it to its default; an empty secret deletes it.
    Raises :class:`InvalidSettings` naming every bad key.
    """
    settings = {
        str(f.get("key")): f
        for f in mf.setting_fields(manifest)
        if not for_bot or f.get("scope") == "bot"
    }
    secrets = set() if for_bot else {str(f.get("key")) for f in mf.secret_fields(manifest)}
    errors: dict[str, str] = {}
    out_settings: dict[str, Any] = {}
    out_secrets: dict[str, str] = {}
    for key, value in values.items():
        if key in secrets:
            if isinstance(value, str):
                out_secrets[key] = value
            else:
                errors[key] = "must be text"
        elif key in settings:
            problem = "" if value is None else _check(settings[key], value)
            if problem:
                errors[key] = problem
            else:
                out_settings[key] = value
        else:
            errors[key] = "is not a setting of this plugin"
    if errors:
        raise InvalidSettings(errors)
    return out_settings, out_secrets


def missing(
    manifest: dict[str, Any], resolved: Mapping[str, Any], secrets_set: set[str]
) -> list[str]:
    """Required settings and secrets that have no value yet."""
    out = [
        str(f.get("key"))
        for f in mf.setting_fields(manifest)
        if f.get("required") and resolved.get(str(f.get("key"))) in (None, "", [])
    ]
    out += [
        str(f.get("key"))
        for f in mf.secret_fields(manifest)
        if f.get("required") and str(f.get("key")) not in secrets_set
    ]
    return out
