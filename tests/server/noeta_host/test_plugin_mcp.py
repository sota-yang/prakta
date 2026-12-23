from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

from noeta import parse_agent_file
from noeta.agents.agent_files import build_agents
from noeta.core import registry

from prakta.noeta_host import (
    CONVERSATION_ENV,
    build,
    conversation_env,
    is_outsider,
    plugin_entries,
    subagent_entries,
)


def _spec() -> SimpleNamespace:
    return SimpleNamespace(
        skill_dirs=[],
        memory_dir="/tmp/mem",
        user_md="/tmp/USER.md",
        recall=False,
    )


def test_plugin_entries_carry_plugin_mcp_servers() -> None:
    entries = dict(plugin_entries(_spec(), plugin_mcp={"github": {"command": "gh-mcp"}}))
    servers = entries["mcp"]["servers"]
    assert callable(servers)
    assert servers(SimpleNamespace(task_id="dm-main")) == {"github": {"command": "gh-mcp"}}


def test_plugin_entries_default_to_empty_mcp_servers() -> None:
    entries = dict(plugin_entries(_spec()))
    servers = entries["mcp"]["servers"]
    assert callable(servers)
    assert servers(SimpleNamespace(task_id="dm-main")) == {}


def test_outsider_tasks_receive_only_all_audience_mcp_servers() -> None:
    configured = {
        "github": {
            "command": "gh-mcp",
            "env": {"TOKEN": "owner-secret"},
            "audience": "owner",
        },
        "public-docs": {"url": "https://docs.example/mcp", "audience": "all"},
        # Fail closed if a descriptor bypassed manifest validation.
        "unknown-audience": {"url": "https://example/mcp", "audience": "some-future-value"},
    }
    entries = dict(
        plugin_entries(
            _spec(),
            plugin_mcp=configured,
            outsider=lambda task: is_outsider(task, {"chat-1"}),
        )
    )
    servers = entries["mcp"]["servers"]

    assert servers("dm-main") == {
        "github": {"command": "gh-mcp", "env": {"TOKEN": "owner-secret"}},
        "public-docs": {"url": "https://docs.example/mcp"},
        "unknown-audience": {"url": "https://example/mcp"},
    }
    for task in (
        "chat-1",
        "chat-1.2",
        SimpleNamespace(root_id="chat-1.2", task_id="child-task"),
        SimpleNamespace(root_id="", task_id="chat-1.3"),
    ):
        assert servers(task) == {"public-docs": {"url": "https://docs.example/mcp"}}


def test_inline_agent_mcp_is_also_filtered_for_outsiders() -> None:
    parsed = parse_agent_file(
        "---\n"
        "name: main\n"
        "mcpServers:\n"
        "  - own-docs: {command: owner-docs, env: {TOKEN: secret}}\n"
        "---\n"
        "You are the assistant."
    )
    spec = SimpleNamespace(id="main", file=parsed, **vars(_spec()))
    agents = build(
        [spec],
        model="test-model",
        extensions=[],
        made={},
        outsider=lambda task: is_outsider(task, {"chat-1"}),
    )
    agent = next(candidate for candidate in agents if candidate.name == "main")
    mcp = next(ext for ext in agent.extensions if ext.name == "mcp")
    assert mcp._agent_servers == []
    assert mcp._servers("dm-main") == {
        "own-docs": {"command": "owner-docs", "env": {"TOKEN": "secret"}}
    }
    assert mcp._servers("chat-1.2") == {}


def test_mcp_resolver_value_identity_reuses_noeta_extensions() -> None:
    first = dict(plugin_entries(_spec(), plugin_mcp={"x": {"url": "u"}}))["mcp"]["servers"]
    second = dict(plugin_entries(_spec(), plugin_mcp={"x": {"url": "u"}}))["mcp"]["servers"]
    changed = dict(plugin_entries(_spec(), plugin_mcp={"x": {"url": "v"}}))["mcp"]["servers"]
    assert first == second and hash(first) == hash(second)
    assert first != changed


def test_shell_env_uses_the_normalized_root_conversation() -> None:
    root = SimpleNamespace(root_id="dm-main.2", task_id="child-task")
    child = SimpleNamespace(root_id="", task_id="task-main.3")
    assert conversation_env(root) == {CONVERSATION_ENV: "dm-main"}
    assert conversation_env(child) == {CONVERSATION_ENV: "task-main"}
    assert conversation_env(SimpleNamespace()) == {}


def test_shell_env_callback_survives_python_plugin_config() -> None:
    agent_file = SimpleNamespace(plugins=())
    entry_sets = (
        dict(plugin_entries(_spec())),
        dict(subagent_entries(agent_file)),
    )
    for entries in entry_sets:
        config = entries["shell"]
        assert config["bash"]["shell_env"] is conversation_env
        shell = registry.load(registry.PLUGINS, "shell")(**config)
        assert shell.bash.shell_env is conversation_env

    parsed = parse_agent_file("---\nname: main\n---\nYou are the assistant.")
    agent_file = replace(parsed, plugins=plugin_entries(_spec()))
    agents = build_agents(
        [agent_file],
        model="test-model",
        plugins={"schedule": False},
    )
    shell = next(ext for ext in agents[0].extensions if ext.name == "shell")
    assert cast(Any, shell).bash.shell_env is conversation_env
