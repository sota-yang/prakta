"""Typed plugin settings declared in the manifest (Decision 26)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from . import manifest as mf

#: The value a setting without a ``default`` resolves to.
_EMPTY: dict[str, Any] = {"string": "", "text": "", "boolean": False}


class InvalidSettings(ValueError):
    """Values that do not fit the manifest; ``errors`` maps key -> why."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def resolve(manifest: dict[str, Any], stored: Mapping[str, Any]) -> dict[str, Any]:
    """Manifest defaults with stored values laid over them."""
    out: dict[str, Any] = {}
    for f in mf.setting_fields(manifest):
        key = str(f.get("key"))
        if key in stored:
            out[key] = stored[key]
        elif "default" in f:
            out[key] = f["default"]
        else:
            out[key] = _EMPTY.get(str(f.get("type")))
    return out


def _check(field: dict[str, Any], value: Any) -> str:
    kind = field.get("type")
    if kind in ("string", "text"):
        return "" if isinstance(value, str) else "must be text"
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
    manifest: dict[str, Any], values: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a settings write; returns (settings, secrets).

    A ``None`` setting resets it to its default; an empty secret deletes it.
    Raises :class:`InvalidSettings` naming every bad key.
    """
    settings = {str(f.get("key")): f for f in mf.setting_fields(manifest)}
    secrets = {str(f.get("key")) for f in mf.secret_fields(manifest)}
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
        if f.get("required") and resolved.get(str(f.get("key"))) in (None, "")
    ]
    out += [
        str(f.get("key"))
        for f in mf.secret_fields(manifest)
        if f.get("required") and str(f.get("key")) not in secrets_set
    ]
    return out
