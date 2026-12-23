from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from prakta.plugins import Plugins


class _Accessor:
    def __init__(self, values: dict[str, str]) -> None:
        self._values = values

    async def get(self, key: str) -> str | None:
        return self._values.get(key)


class _Auth:
    def __init__(self, secrets: dict[str, dict[str, str]]) -> None:
        self._secrets = secrets

    def plugin_secrets(self, name: str) -> _Accessor:
        return _Accessor(self._secrets.get(name, {}))


def _plugins(rows: dict[str, dict[str, Any]], secrets: dict[str, dict[str, str]]) -> Plugins:
    p = object.__new__(Plugins)
    p._rows = rows
    p._found = {
        name: SimpleNamespace(problems=[], manifest=row.get("manifest", {}))
        for name, row in rows.items()
    }
    p.auth = _Auth(secrets)
    return p


@pytest.mark.asyncio
async def test_mcp_servers_merge_enabled_plugins_and_resolve_secrets() -> None:
    p = _plugins(
        {
            "gh": {
                "enabled": True,
                "manifest": {
                    "brings": {
                        "mcp": [
                            "display-only",
                            {
                                "name": "github",
                                "command": "gh-mcp",
                                "env": {"TOKEN": {"secret": "GH_TOKEN"}},
                            },
                            {
                                "name": "public-docs",
                                "audience": "all",
                                "url": "https://docs.example/mcp",
                                "headers": {"X-Key": {"secret": "DOCS_KEY"}},
                            },
                        ]
                    }
                },
            },
            "off": {
                "enabled": False,
                "manifest": {"brings": {"mcp": [{"name": "hidden", "url": "http://x"}]}},
            },
        },
        {"gh": {"GH_TOKEN": "tok-123", "DOCS_KEY": "docs-secret"}},
    )
    servers = await p.mcp_servers()
    assert servers == {
        "github": {"command": "gh-mcp", "env": {"TOKEN": "tok-123"}, "plugin": "gh"},
        "public-docs": {
            "audience": "all",
            "plugin": "gh",
            "url": "https://docs.example/mcp",
            "headers": {"X-Key": "docs-secret"},
        },
    }


@pytest.mark.asyncio
async def test_mcp_servers_skip_unhealthy_plugin() -> None:
    p = _plugins(
        {"bad": {"enabled": True, "manifest": {"brings": {"mcp": [{"name": "x", "url": "u"}]}}}},
        {},
    )
    p._found = {"bad": SimpleNamespace(problems=["import failed"])}
    assert await p.mcp_servers() == {}
