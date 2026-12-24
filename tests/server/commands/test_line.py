"""The table itself, reading a line, the help and what a failure looks like."""

from __future__ import annotations

import inspect
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from prakta import cli, server_cli
from prakta.commands import (
    NOUNS,
    ApiError,
    Client,
    Command,
    HelpWanted,
    Param,
    UsageError,
    command_help,
    noun_page,
    overview,
    read,
)

COMMANDS = [command for noun in NOUNS.values() for command in noun.commands]


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c.name)
def test_a_command_takes_what_its_function_takes(command: Command) -> None:
    here, *takes = inspect.signature(command.run).parameters.values()
    assert here.name == "here"
    names = {param.name for param in command.params}
    assert len(names) == len(command.params)
    named = {p.name: p for p in takes if p.kind is not p.VAR_KEYWORD}
    assert set(named) <= names
    if len(named) == len(takes):
        assert names == set(named)
    for param in command.params:
        if param.name in named:
            optional = named[param.name].default is not inspect.Parameter.empty
            assert optional != param.required, param.name


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c.name)
def test_the_table_is_in_order(command: Command) -> None:
    assert NOUNS[command.noun].name == command.noun
    assert command.summary and not command.summary.endswith(".")
    bare = [param for param in command.params if param.bare]
    assert all(not param.many for param in bare[:-1]), "nothing can follow a list of words"
    optional = [not param.required for param in bare]
    assert optional == sorted(optional), "a needed word after one that may be missing"
    assert all(param.help for param in command.params)


def test_the_help_names_everything() -> None:
    page = overview()
    for noun in NOUNS.values():
        [verbs] = [
            page.splitlines()[at + 1]
            for at, line in enumerate(page.splitlines())
            if line.startswith(f"{noun.name} ")
        ]
        assert verbs.split() == [command.verb for command in noun.commands]
        for command in noun.commands:
            assert command_help(command) in noun_page(noun)
            for param in command.params:
                shown = param.shown or param.name.upper()
                assert (shown if param.bare else param.option) in command_help(command) or (
                    param.on_off and "--on" in command_help(command)
                )
    assert len(page.splitlines()) < 40


LINE = Command(
    "thing",
    "do",
    "do it",
    lambda here: None,  # type: ignore[arg-type,return-value]
    (
        Param("id", "Which.", required=True, bare=True),
        Param("words", "More.", bare=True, many=True),
        Param("text", "What.", required=True, from_file=True),
        Param("count", "How many.", int),
        Param("kind", "Of what kind.", choices=("a", "b")),
        Param("read_only", "Only look.", bool),
        Param("enabled", "Whether.", bool, on_off=True),
        Param("tag", "Repeatable.", many=True),
    ),
)


def _read(*words: str, stdin: str = "") -> dict[str, Any]:
    return read(LINE, words, lambda: stdin)


def test_reading_a_line(tmp_path: Path) -> None:
    assert _read("x", "--text", "a b") == {"id": "x", "text": "a b"}
    assert _read("--text=a=b", "x", "y", "--count", "-3", "z") == {
        "id": "x",
        "words": ["y", "z"],
        "text": "a=b",
        "count": -3,
    }
    given = _read("x", "--text", "--", "--read-only", "--off", "--tag", "1", "--tag", "2")
    assert given == {
        "id": "x",
        "text": "--",
        "read_only": True,
        "enabled": False,
        "tag": ["1", "2"],
    }
    assert _read("x", "--text", "t", "--", "run", "--flag")["words"] == ["run", "--flag"]
    file = tmp_path / "text.md"
    file.write_text("from a file\n")
    assert _read("x", "--text-file", str(file))["text"] == "from a file\n"
    assert _read("x", "--text-file", "-", stdin="typed")["text"] == "typed"
    # What every command takes may stand anywhere but where a value does.
    common: set[str] = set()
    given = read(LINE, ["--json", "x", "--text", "-h"], lambda: "", common)
    assert (given, common) == ({"id": "x", "text": "-h"}, {"--json"})
    assert _read("x", "--text", "t", "--", "--json", "-h")["words"] == ["--json", "-h"]
    with pytest.raises(HelpWanted):
        _read("x", "--help")


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (("x",), "needs --text"),
        ((), "needs ID and --text"),
        (("x", "--text"), "--text needs a value"),
        (("x", "--text", "--read-only"), "--text needs a value"),
        (("x", "--text", "--json"), "--text needs a value"),
        (("x", "--text", "t", "--count", "many"), "takes a number"),
        (("x", "--text", "t", "--kind", "c"), "one of a, b"),
        (("x", "--text", "t", "--text-file", "-"), "there twice"),
        (("x", "--text", "t", "--on", "--off"), "there twice"),
        (("x", "--text", "t", "--read-only=yes"), "takes no value"),
        (("x", "--txt", "t"), "no option --txt; there are: --text"),
        (("x", "-t", "t"), "no option -t"),
        (("x", "--text-file", "/none/there"), "cannot read"),
    ],
)
def test_a_line_that_cannot_be_read_says_why(words: tuple[str, ...], said: str) -> None:
    with pytest.raises(UsageError, match=said):
        _read(*words)


def test_a_word_too_many_is_most_likely_missing_quotes() -> None:
    [stop] = [c for c in NOUNS["task"].commands if c.verb == "stop"]
    with pytest.raises(UsageError, match="'now' is too much; put a text with spaces in quotes"):
        read(stop, ["task-1", "now"], str)


def _main(capsys: pytest.CaptureFixture[str], *words: str) -> tuple[int, str, str]:
    code = 0
    try:
        cli.main(words)
    except SystemExit as exc:
        code = int(exc.code or 0)
    printed = capsys.readouterr()
    return code, printed.out, printed.err


def test_what_does_not_exist_says_what_does(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = _main(capsys, "wrkr", "list")
    assert code == 2 and "task, worker" in err and "serve" in err
    code, _, err = _main(capsys, "worker", "read", "w-1")
    assert code == 2 and "worker has no 'read'; there are: list, show, start" in err
    code, _, err = _main(capsys, "worker", "show")
    assert code == 2 and "usage: prakta worker show WORKER" in err

    for words in ((), ("help",), ("--help",)):
        code, out, _ = _main(capsys, *words)
        assert code == 0 and overview() in out and "rollback" in out
    for words in (("task",), ("task", "help"), ("task", "--help")):
        assert _main(capsys, *words) == (0, noun_page(NOUNS["task"]) + "\n", "")
    code, out, _ = _main(capsys, "task", "start", "--help")
    assert code == 0 and "--prompt-file" not in out.splitlines()[0] and "--prompt-file" in out


def test_the_first_page_names_the_verbs_of_the_server() -> None:
    [verbs] = [
        action.choices
        for action in server_cli.build_parser()._actions
        if action.dest == "command" and action.choices
    ]
    assert tuple(verbs) == cli.SERVER
    assert not set(verbs) & set(NOUNS)


def test_without_a_server_a_command_says_so(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secrets = tmp_path / "secrets.json"
    monkeypatch.setenv("PRAKTA_SECRETS_FILE", str(secrets))
    monkeypatch.setenv("PRAKTA_URL", "http://127.0.0.1:9")
    code, _, err = _main(capsys, "task", "list")
    assert code == 1 and "no secrets file" in err
    secrets.write_text('{"owner_token": "t"}')
    code, _, err = _main(capsys, "task", "list")
    assert code == 1 and "cannot reach Prakta at http://127.0.0.1:9" in err


def _client(answer: httpx.Response) -> Client:
    transport = httpx.MockTransport(lambda request: answer)
    return Client(httpx.AsyncClient(transport=transport, base_url="http://prakta"))


async def test_a_refusal_comes_with_its_details_and_without_secrets() -> None:
    body = {
        "error": {
            "code": "dirty",
            "message": "refusing to merge; token=abc123 https://me:pw@host/x",
            "details": [{"files": ["health.py"], "token": "do-not-print"}],
        }
    }
    with pytest.raises(ApiError) as caught:
        await _client(httpx.Response(409, json=body)).post("/api/x")
    said = str(caught.value)
    assert (caught.value.status, caught.value.code) == (409, "dirty")
    assert "refusing to merge" in said and "health.py" in said
    assert not any(secret in said for secret in ("abc123", "pw@", "do-not-print"))

    with pytest.raises(ApiError, match="not found: no task"):
        missing = {"error": {"code": "not_found", "message": "no task"}}
        await _client(httpx.Response(404, json=missing)).get("/api/x")
    with pytest.raises(ApiError, match="502"):
        await _client(httpx.Response(502, text="<html>")).get("/api/x")


def test_serve_tells_the_shells_it_runs_where_it_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Set first, or what `advertise` puts there would outlive this test.
    monkeypatch.setenv("PRAKTA_URL", "")
    monkeypatch.setenv("PRAKTA_CLI", "")
    monkeypatch.setenv("PATH", "/usr/bin")
    for _ in range(2):  # a restart finds its own link
        server_cli.advertise("0.0.0.0", 7899, tmp_path)
    assert os.environ["PRAKTA_URL"] == "http://127.0.0.1:7899"
    own = Path(os.environ["PRAKTA_CLI"])
    first = Path(os.environ["PATH"].split(os.pathsep)[0])
    assert [f.name for f in first.iterdir()] == ["prakta"]
    assert (first / "prakta").resolve() == own.resolve() and own.is_file()
