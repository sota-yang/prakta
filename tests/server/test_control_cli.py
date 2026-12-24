from __future__ import annotations

import argparse
import io
import json
import urllib.error
from contextlib import redirect_stdout
from typing import Any, cast

import pytest

from prakta import control_cli, conversation_cli


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prakta")
    commands = parser.add_subparsers(dest="command", required=True)
    control_cli.add_parser(commands)
    return parser


def _args(**kw: object) -> argparse.Namespace:
    base = {
        "command": "worker",
        "worker_command": "read",
        "session": "w1",
        "after": 0,
        "limit": 50,
        "json": False,
    }
    base.update(kw)
    return argparse.Namespace(**base)


class _Client:
    def get(self, path: str, **params: object) -> object:
        if path.endswith("/worker-events"):
            return {
                "items": [
                    {"seq": 1, "event": {"type": "said", "text": "我开始了"}},
                    {"seq": 2, "event": {"type": "tool", "name": "Edit"}},
                ]
            }
        return {"status": "done", "title": "修 bug"}


def test_worker_read_renders_events(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_client = type("C", (), {"from_env": staticmethod(lambda: _Client())})
    monkeypatch.setattr(control_cli, "Client", fake_client)
    out = io.StringIO()
    with redirect_stdout(out):
        control_cli.run(_args())
    text = out.getvalue()
    assert "修 bug" in text
    assert "我开始了" in text
    assert "Edit" in text


def test_event_text_clips() -> None:
    assert control_cli._event_text({"type": "said", "text": "x" * 300}).endswith("…")
    assert control_cli._event_text({}) == ""


def test_worker_read_prints_full_final_text_and_falls_back_for_empty_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    final = "完整答案第二行\n" + "x" * 500

    class ReadClient:
        def get(self, path: str, **params: object) -> object:
            if path.endswith("/worker-events"):
                return {"items": [{"seq": 9, "event": {"type": "ended", "final_text": final}}]}
            return {"kind": "worker", "title": "", "branch": "fix-502", "status": "done"}

    monkeypatch.setattr(
        control_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: ReadClient())})
    )
    out = io.StringIO()
    with redirect_stdout(out):
        control_cli.run(_args())
    rendered = out.getvalue()
    assert final in rendered
    assert "# fix-502 — done" in rendered
    assert control_cli._event_text({"type": "ended", "final_text": ""}) == ""


def test_worker_read_prints_asked_questions_and_zero_based_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ReadClient:
        def get(self, path: str, **params: object) -> object:
            if path.endswith("/worker-events"):
                return {
                    "items": [
                        {
                            "seq": 3,
                            "event": {
                                "type": "asked",
                                "ask_id": "q1",
                                "kind": "question",
                                "title": "",
                                "questions": [
                                    {
                                        "question": "用哪个端口?",
                                        "options": [
                                            {"label": "8080"},
                                            {"label": "9090", "description": "备用"},
                                        ],
                                    }
                                ],
                            },
                        }
                    ]
                }
            return {"kind": "worker", "title": "w1", "status": "waiting"}

    monkeypatch.setattr(
        control_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: ReadClient())})
    )
    out = io.StringIO()
    with redirect_stdout(out):
        control_cli.run(_args())
    rendered = out.getvalue()
    assert "问题: 用哪个端口?" in rendered
    assert "[0] 8080" in rendered
    assert "[1] 9090 — 备用" in rendered
    assert control_cli._event_text({"type": "asked", "title": "", "questions": []}) == ""


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def get(self, path: str, **params: object) -> object:
        self.calls.append(("GET", path, params))
        if path.endswith("/repo-scan"):
            return {"items": [{"path": "/r", "last_commit_at": "2026-01-01"}]}
        if path == "/api/machines":
            return {"items": [{"id": "m1", "name": "main"}]}
        if path == "/api/settings/general":
            return {"default_coder": ""}
        if path == "/api/workers":
            return {"items": [{"id": "claude_code", "name": "Claude Code"}]}
        if path == "/api/asks":
            return {"items": [{"id": "ask-1", "session_id": "w1", "state": "open"}]}
        if path.startswith("/api/sessions/") and path.count("/") == 3:
            return {
                "id": "w1",
                "kind": "worker",
                "project_id": "p",
                "branch": "b",
                "status": "done",
            }
        return {"items": []}

    def post(self, path: str, body: object = None, **kwargs: object) -> object:
        self.calls.append(("POST", path, body))
        if path.endswith("/merge"):
            return {"merged": True, "via": "squash", "commit": "abc"}
        return {"id": "w-new", "status": "running"}

    def patch(self, path: str, body: object = None) -> object:
        self.calls.append(("PATCH", path, body))
        return {"id": path.rsplit("/", 1)[-1]}

    def delete(self, path: str) -> object:
        self.calls.append(("DELETE", path, None))
        return None


def _recording(monkeypatch: pytest.MonkeyPatch) -> _RecordingClient:
    fake = _RecordingClient()
    monkeypatch.delenv(control_cli.CONVERSATION_ENV, raising=False)
    monkeypatch.setattr(
        control_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: fake)})
    )
    return fake


def _ns(**kw: object) -> argparse.Namespace:
    base: dict[str, object] = {"json": False}
    base.update(kw)
    return argparse.Namespace(**base)


def test_worker_start_builds_new_branch_body(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    args = _ns(
        command="worker",
        worker_command="start",
        project="p",
        title="",
        prompt="do it",
        worker=None,
        branch=None,
        new_branch=None,
        read_only=False,
        in_place=False,
        model="",
        effort=None,
    )
    control_cli.run(args)
    post = next(c for c in fake.calls if c[0] == "POST")
    method, path, body = post
    assert (method, path) == ("POST", "/api/sessions")
    assert body == {
        "kind": "worker",
        "worker": "claude_code",  # resolved from the first installed worker
        "prompt": "do it",
        "project_id": "p",
        "branch": {"mode": "new", "name": None},
        "read_only": False,
        "in_place": False,
    }


def test_the_default_worker_is_one_that_is_logged_in() -> None:
    client = _RecordingClient()
    install = {"state": "installed", "logged_in": True}
    client.get = lambda path, **params: {  # type: ignore[method-assign]
        "/api/settings/general": {"default_coder": ""},
        "/api/workers": {"items": [{"id": "claude_code"}, {"id": "codex"}]},
        "/api/machines": {
            "items": [
                {
                    "workers": [
                        {**install, "worker_id": "claude_code", "logged_in": False},
                        {**install, "worker_id": "codex"},
                    ]
                }
            ]
        },
    }[path]
    assert control_cli._resolve_worker(cast(Any, client), None) == "codex"


def test_worker_start_uses_configured_default_coder(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _RecordingClient()
    fake.get = lambda path, **params: {  # type: ignore[method-assign]
        "/api/settings/general": {"default_coder": "codex"},
        "/api/workers": {"items": [{"id": "claude_code"}]},
    }.get(path, {"items": []})
    monkeypatch.setattr(
        control_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: fake)})
    )
    control_cli.run(
        _ns(
            command="worker",
            worker_command="start",
            project="p",
            title="",
            prompt="do it",
            worker=None,
            branch=None,
            new_branch=None,
            read_only=False,
            in_place=False,
            model="",
            effort=None,
        )
    )
    body = next(c[2] for c in fake.calls if c[0] == "POST")
    assert body["worker"] == "codex"


def test_worker_start_in_place_implies_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    args = _ns(
        command="worker",
        worker_command="start",
        project="p",
        title="",
        prompt="look",
        worker="claude",
        branch=None,
        new_branch=None,
        read_only=False,
        in_place=True,
        model="m",
        effort="high",
    )
    control_cli.run(args)
    body = fake.calls[0][2]
    assert body["read_only"] is True
    assert body["in_place"] is True
    assert body["branch"] == {"mode": "new", "name": None}
    assert body["worker"] == "claude"
    assert body["effort"] == "high"


@pytest.mark.parametrize("target", ["--branch main", "--new-branch feat/x"])
def test_worker_start_in_place_excludes_named_branches(target: str) -> None:
    with pytest.raises(SystemExit) as exc:
        _parser().parse_args(
            ["worker", "start", "--project", "p", "--prompt", "look", "--in-place", *target.split()]
        )
    assert exc.value.code == 2


def test_worker_tell_and_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    control_cli.run(_ns(command="worker", worker_command="tell", session="w1", text="go"))
    control_cli.run(_ns(command="worker", worker_command="stop", session="w1"))
    assert ("POST", "/api/sessions/w1/messages", {"text": "go"}) in fake.calls
    assert ("POST", "/api/sessions/w1/stop", None) in fake.calls


def test_worker_answer_finds_open_ask_and_posts_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    control_cli.run(
        _ns(
            command="worker",
            worker_command="answer",
            session="w1",
            ask=None,
            text="选 B",
            option_index=None,
            json=False,
        )
    )
    assert ("GET", "/api/sessions/w1", {}) in fake.calls
    assert ("GET", "/api/asks", {"state": "open", "session_id": "w1"}) in fake.calls
    assert ("POST", "/api/asks/ask-1/answer", {"text": "选 B"}) in fake.calls


@pytest.mark.parametrize(
    "extra",
    [(), ("--text", "选 B", "--option-index", "1")],
)
def test_worker_answer_requires_exactly_one_answer_source(extra: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as exc:
        _parser().parse_args(["worker", "answer", "w1", *extra])
    assert exc.value.code == 2


def test_worker_answer_missing_session_stops_before_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)

    def missing(path: str, **params: object) -> object:
        fake.calls.append(("GET", path, params))
        raise control_cli.CliError("not found: no session")

    fake.get = missing  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        control_cli.run(
            _ns(
                command="worker",
                worker_command="answer",
                session="missing",
                ask=None,
                text="answer",
                option_index=None,
                json=False,
            )
        )
    assert [(method, path) for method, path, _ in fake.calls] == [("GET", "/api/sessions/missing")]


def test_worker_answer_rejects_a_conversation_session(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    original_get = fake.get

    def conversation(path: str, **params: object) -> object:
        if path == "/api/sessions/conv1":
            return {"id": "conv1", "kind": "conversation"}
        return original_get(path, **params)

    fake.get = conversation  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        control_cli.run(
            _ns(
                command="worker",
                worker_command="answer",
                session="conv1",
                ask=None,
                text="answer",
                option_index=None,
                json=False,
            )
        )
    assert not any(path == "/api/asks" for _, path, _ in fake.calls)


def test_worker_answer_requires_text_or_index(monkeypatch: pytest.MonkeyPatch) -> None:
    _recording(monkeypatch)
    with pytest.raises(SystemExit):
        control_cli.run(
            _ns(
                command="worker",
                worker_command="answer",
                session="w1",
                ask=None,
                text="   ",
                option_index=None,
                json=False,
            )
        )


def test_worker_merge_resolves_project_branch_from_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _recording(monkeypatch)
    timeouts: list[float] = []
    original_post = fake.post

    def post(path: str, body: object = None, **kwargs: object) -> object:
        timeouts.append(float(kwargs["timeout"]))
        return original_post(path, body)

    fake.post = post  # type: ignore[method-assign]
    out = io.StringIO()
    with redirect_stdout(out):
        control_cli.run(
            _ns(command="worker", worker_command="merge", session="w1", method="squash")
        )
    assert ("POST", "/api/projects/p/branches/b/merge", {"strategy": "squash"}) in fake.calls
    assert timeouts == [360]
    assert "merged b" in out.getvalue()


def test_worker_merge_timeout_points_at_session_and_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _recording(monkeypatch)

    def timeout(path: str, body: object = None, **kwargs: object) -> object:
        raise control_cli.CliError("timed out after 360s waiting for Prakta")

    fake.post = timeout  # type: ignore[method-assign]
    with pytest.raises(control_cli.CliError) as exc:
        control_cli._worker_merge(
            _ns(command="worker", worker_command="merge", session="w1", method="squash")
        )
    message = str(exc.value)
    assert "w1" in message and "branch b" in message
    assert "check the session state and the branch" in message


def test_project_add_machine_name_resolves(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    control_cli.run(
        _ns(
            command="project",
            project_command="add",
            path="/data/r",
            remote_url=None,
            name=None,
            machine="main",
        )
    )
    body = fake.calls[-1][2]
    assert body == {"mode": "path", "path": "/data/r", "machine_id": "m1"}


def test_project_scan_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _recording(monkeypatch)
    out = io.StringIO()
    with redirect_stdout(out):
        control_cli.run(_ns(command="project", project_command="scan", machine=None, root=None))
    assert ("GET", "/api/projects/repo-scan", {}) in fake.calls
    assert "/r" in out.getvalue()


def _http_error(body: object) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://127.0.0.1/api/projects/p/branches/b/merge",
        409,
        "Conflict",
        {},
        io.BytesIO(json.dumps(body).encode()),
    )


def test_http_error_preserves_code_and_merge_details() -> None:
    exc = _http_error(
        {
            "error": {
                "code": "dirty",
                "message": "refusing to merge over uncommitted changes",
                "details": [{"branch": ["health.py", "notes.md"]}],
            }
        }
    )
    message = conversation_cli._error_message(exc)
    assert "refusing to merge" in message
    assert "code=dirty" in message
    assert "health.py" in message and "notes.md" in message


def test_http_error_details_redact_secret_values() -> None:
    exc = _http_error(
        {
            "error": {
                "code": "busy",
                "message": "worker is running",
                "details": [{"session_id": "w1", "token": "do-not-print"}],
            }
        }
    )
    message = conversation_cli._error_message(exc)
    assert "code=busy" in message and "w1" in message
    assert "do-not-print" not in message
    assert "[redacted]" in message


def test_cli_error_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> object:
        raise control_cli.CliError("boom")

    monkeypatch.setattr(control_cli, "Client", type("C", (), {"from_env": staticmethod(_boom)}))
    with pytest.raises(SystemExit):
        control_cli.run(_ns(command="project", project_command="list"))


def test_worker_start_uses_conversation_env_and_explicit_flag_wins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _recording(monkeypatch)
    monkeypatch.setenv(control_cli.CONVERSATION_ENV, "dm-main.2")
    argv = ["worker", "start", "--project", "p", "--prompt", "do it", "--worker", "cc"]
    control_cli.run(_parser().parse_args(argv))
    body = next(c[2] for c in fake.calls if c[0] == "POST")
    assert body["conversation_id"] == "dm-main.2"

    control_cli.run(_parser().parse_args([*argv, "--conversation", "task-9"]))
    bodies = [c[2] for c in fake.calls if c[0] == "POST"]
    assert bodies[-1]["conversation_id"] == "task-9"


class _ResultClient:
    def __init__(self, statuses: list[str], *, final_text: str = "complete answer") -> None:
        self.statuses = list(statuses)
        self.final_text = final_text
        self.calls: list[tuple[str, dict[str, object]]] = []

    def get(self, path: str, **params: object) -> object:
        self.calls.append((path, params))
        if path == "/api/sessions/w1":
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return {
                "id": "w1",
                "kind": "worker",
                "title": "fix it",
                "status": status,
                "project_id": "p",
                "branch_id": "p/fix",
                "branch": "fix",
                "parent_session_id": "dm-main",
            }
        if path == "/api/sessions/w1/worker-events":
            return {
                "items": [
                    {"seq": 1, "event": {"type": "said", "text": "working"}},
                    {
                        "seq": 2,
                        "event": {"type": "ended", "final_text": self.final_text, "failure": None},
                    },
                ]
            }
        if path == "/api/asks":
            return {"items": []}
        if path == "/api/projects/p/branches":
            return {"items": [{"name": "fix", "id": "p/fix", "head_sha": "abc123def456"}]}
        return {"items": []}


def _result_client(monkeypatch: pytest.MonkeyPatch, client: _ResultClient) -> None:
    monkeypatch.setattr(
        control_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: client)})
    )


def test_worker_collect_returns_full_result_and_stable_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    final = "first line\n" + "x" * 10_000
    client = _ResultClient(["done"], final_text=final)
    _result_client(monkeypatch, client)
    control_cli.run(_parser().parse_args(["worker", "collect", "w1", "--json"]))
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "id": "w1",
        "status": "done",
        "title": "fix it",
        "branch": "fix",
        "head_sha": "abc123def456",
        "conversation_id": "dm-main",
        "final_text": final,
        "failure": None,
        "failure_message": "",
        "open_asks": [],
    }
    assert not any(path.endswith("/diff") for path, _ in client.calls)


@pytest.mark.parametrize("status", ["done", "failed", "cancelled", "interrupted", "waiting"])
def test_worker_wait_returns_on_every_terminal_or_waiting_state(
    status: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _ResultClient([status])
    _result_client(monkeypatch, client)
    control_cli.run(_parser().parse_args(["worker", "wait", "w1", "--json"]))
    assert json.loads(capsys.readouterr().out)["status"] == status


def test_worker_wait_polls_then_shows_waiting_question_and_options(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _ResultClient(["running", "waiting"])
    _result_client(monkeypatch, client)
    sleeps: list[float] = []
    monkeypatch.setattr(control_cli.time, "sleep", sleeps.append)

    def events(path: str, **params: object) -> object:
        if path.endswith("/worker-events"):
            return {
                "items": [
                    {
                        "seq": 1,
                        "event": {
                            "type": "asked",
                            "ask_id": "engine-q1",
                            "title": "",
                            "questions": [
                                {
                                    "question": "用哪个端口?",
                                    "options": [{"label": "8080"}, {"label": "9090"}],
                                }
                            ],
                        },
                    }
                ]
            }
        return _ResultClient.get(client, path, **params)

    client.get = events  # type: ignore[method-assign]
    control_cli.run(
        _parser().parse_args(["worker", "wait", "w1", "--timeout", "5", "--interval", "1"])
    )
    rendered = capsys.readouterr().out
    assert sleeps == [1.0]
    assert "问题: 用哪个端口?" in rendered
    assert "[0] 8080" in rendered and "[1] 9090" in rendered


def test_collected_option_index_is_the_one_answer_accepts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _recording(monkeypatch)
    original_get = fake.get

    def with_permission_ask(path: str, **params: object) -> object:
        if path == "/api/asks":
            fake.calls.append(("GET", path, params))
            options = [{"label": "允许"}, {"label": "不允许"}]
            return {"items": [{"id": "ask-1", "question": "**Bash**", "options": options}]}
        return original_get(path, **params)

    fake.get = with_permission_ask  # type: ignore[method-assign]
    control_cli.run(_parser().parse_args(["worker", "collect", "w1"]))
    rendered = capsys.readouterr().out
    assert "[0] 允许" in rendered and "[1] 不允许" in rendered

    control_cli.run(_parser().parse_args(["worker", "answer", "w1", "--option-index", "0"]))
    assert ("POST", "/api/asks/ask-1/answer", {"option_index": 0}) in fake.calls


def test_worker_wait_timeout_says_it_may_still_run_and_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _ResultClient(["running"])
    _result_client(monkeypatch, client)
    with pytest.raises(SystemExit) as exc:
        control_cli.run(
            _parser().parse_args(["worker", "wait", "w1", "--timeout", "0", "--interval", "1"])
        )
    assert exc.value.code == 1
    error = capsys.readouterr().err
    assert "timed out after 0s" in error
    assert "may still be running" in error
    assert "worker collect w1" in error
