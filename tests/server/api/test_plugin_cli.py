"""``prakta plugin`` and ``prakta agent`` as the main Bot types them, against
the running application."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from prakta import cli, conversation_cli

pytestmark = pytest.mark.asyncio

Run = Callable[..., Awaitable[str]]


@pytest.fixture
async def run(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Run:
    """Run one command line and return what it printed, its error too."""
    loop = asyncio.get_running_loop()

    def send(self: Any, method: str, path: str, params: Any, data: Any, kind: str, t: float) -> Any:
        sent = world["http"].request(
            method, path, params={k: v for k, v in params.items() if v is not None}, content=data
        )
        answer = asyncio.run_coroutine_threadsafe(sent, loop).result(20)
        if answer.status_code >= 400:
            raise conversation_cli.CliError(answer.json()["error"]["message"])
        return answer.content

    monkeypatch.setattr(conversation_cli.Client, "_send", send)
    monkeypatch.setattr(conversation_cli, "owner_token", lambda path: "token")

    async def run(*line: str, stdin: str = "") -> str:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        try:
            await asyncio.to_thread(cli.main, line)
        except SystemExit as exc:
            assert exc.code == 1
        printed = capsys.readouterr()
        return printed.out + printed.err

    return run


async def test_a_plugin_is_set_up_from_the_command_line(run: Run) -> None:
    shown = await run("plugin", "show", "demo_card")
    assert "demo_card  on  Demo Card Plugin" in shown
    assert 'greeting = "hi"  (Greeting, string)' in shown

    assert await run("plugin", "set", "demo_card", "greeting=早 安") == "saved greeting\n"
    assert 'greeting = "早 安"' in await run("plugin", "show", "demo_card")
    await run("plugin", "set", "demo_card", "greeting=")
    assert 'greeting = "hi"' in await run("plugin", "show", "demo_card")
    assert "not a setting of demo_card" in await run("plugin", "set", "demo_card", "hello=x")
    assert "key=value" in await run("plugin", "set", "demo_card", "hello")

    assert "demo_card  off" in await run("plugin", "disable", "demo_card")
    assert (
        await run("plugin", "connect", "demo_card")
        == "demo_card  on  Demo Card Plugin  works: 可用\n"
    )
    assert "nothing" in await run("plugin", "connect", "nothing")


async def test_a_key_comes_on_stdin_and_is_not_shown(
    world: dict[str, Any], run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    http = world["http"]
    for plugin in [p["id"] for p in (await http.get("/api/plugins")).json()["items"]]:
        fields = (await http.get(f"/api/plugins/{plugin}/settings")).json()["secret_fields"]
        if fields:
            break
    key = fields[0]["key"]
    missed = await run("plugin", "set", plugin, "--secret", "NOPE", stdin="sk-1\n")
    assert "NOPE" in missed and "sk-1" not in missed
    saved = await run("plugin", "set", plugin, "--secret", key, stdin="sk-1\n")
    assert saved == f"saved {key}\n"
    shown = await run("plugin", "show", plugin)
    assert f"{key}: set" in shown and "sk-1" not in shown

    # A pipe that brought nothing does not take the key away.
    assert "--clear" in await run("plugin", "set", plugin, "--secret", key, stdin="\n")
    assert f"{key}: set" in await run("plugin", "show", plugin)
    became: list[Any] = []
    monkeypatch.setattr("os.execvpe", lambda file, argv, env: became.append((argv, env[key])))
    await run("plugin", "run", plugin, "--", "tool", "--login")
    assert became == [(["tool", "--login"], "sk-1")]
    assert "after --" in await run("plugin", "run", plugin)

    assert "not a secret" in await run("plugin", "set", plugin, "--clear", "NOPE")
    await run("plugin", "set", plugin, "--clear", key)
    assert f"{key}: not set" in await run("plugin", "show", plugin)


async def test_what_a_bot_may_use_and_how_hard_it_thinks(world: dict[str, Any], run: Run) -> None:
    http = world["http"]
    allow = ("plugin", "allow", "demo_card", "--bot", "main")
    assert "greet  ask  Greet" in await run(*allow)
    assert "greet  allow  Greet" in await run(*allow, "--action", "greet=allow")
    assert "main  demo_card  off" in await run(*allow, "--off")
    assert "name=allow" in await run(*allow, "--action", "greet=auto")

    assert "updated Bot main" in await run("agent", "update", "main", "--effort", "high")
    assert (await http.get("/api/agents/main")).json()["effort"] == "high"
