from __future__ import annotations

import argparse
import io
from contextlib import redirect_stdout

import pytest

from prakta import schedule_cli


class _Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []

    def get(self, path: str, **params: object) -> object:
        self.calls.append(("GET", path, params))
        return {"items": [{"id": "sch-1", "enabled": True, "cron": "0 9 * * *", "title": "t"}]}

    def post(self, path: str, body: object = None) -> object:
        self.calls.append(("POST", path, body))
        return {"id": "sch-new"}

    def patch(self, path: str, body: object = None) -> object:
        self.calls.append(("PATCH", path, body))
        return {"id": path.rsplit("/", 1)[-1]}

    def delete(self, path: str) -> object:
        self.calls.append(("DELETE", path, None))
        return None


def _run(monkeypatch: pytest.MonkeyPatch, args: argparse.Namespace, client: _Client) -> None:
    monkeypatch.setattr(
        schedule_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: client)})
    )
    schedule_cli.run(args)


def _ns(**kw: object) -> argparse.Namespace:
    base: dict[str, object] = {"json": False}
    base.update(kw)
    return argparse.Namespace(**base)


def test_schedule_create_message(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    _run(
        monkeypatch,
        _ns(
            schedule_command="create",
            agent="main",
            title="汇总",
            message="汇总待办",
            plugin=None,
            job=None,
            cron="0 9 * * 1-5",
            when=None,
            timezone=None,
            disable=False,
        ),
        client,
    )
    body = client.calls[-1][2]
    assert body == {
        "agent_id": "main",
        "enabled": True,
        "cron": "0 9 * * 1-5",
        "title": "汇总",
        "message": "汇总待办",
    }


def test_schedule_create_when_and_disable(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    _run(
        monkeypatch,
        _ns(
            schedule_command="create",
            agent="main",
            title=None,
            message="hi",
            plugin=None,
            job=None,
            cron=None,
            when="每天 9:00",
            timezone="Asia/Shanghai",
            disable=True,
        ),
        client,
    )
    body = client.calls[-1][2]
    assert body["when"] == "每天 9:00"
    assert body["timezone"] == "Asia/Shanghai"
    assert body["enabled"] is False


def test_schedule_update_enable_and_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    _run(
        monkeypatch,
        _ns(
            schedule_command="update",
            schedule_id="sch-1",
            title=None,
            message=None,
            cron=None,
            when=None,
            timezone=None,
            enable=True,
            disable=False,
        ),
        client,
    )
    assert ("PATCH", "/api/schedules/sch-1", {"enabled": True}) in client.calls
    _run(monkeypatch, _ns(schedule_command="delete", schedule_id="sch-1"), client)
    assert ("DELETE", "/api/schedules/sch-1", None) in client.calls


def test_schedule_list_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    out = io.StringIO()
    with redirect_stdout(out):
        _run(monkeypatch, _ns(schedule_command="list", agent=None), client)
    assert "sch-1" in out.getvalue()


def _parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    schedule_cli.add_parser(parser.add_subparsers(dest="command"))
    return parser.parse_args(argv)


def test_schedule_session_sets_and_clears_the_target(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    create = [
        "schedule",
        "create",
        "--agent",
        "review",
        "--message",
        "看一周",
        "--cron",
        "0 9 * * 1",
    ]
    _run(monkeypatch, _parse(*create, "--session", "dm-review"), client)
    assert client.calls[-1][2]["session_id"] == "dm-review"  # type: ignore[index]
    _run(monkeypatch, _parse(*create), client)
    assert "session_id" not in client.calls[-1][2]  # type: ignore[operator]

    _run(monkeypatch, _parse("schedule", "update", "sch-1", "--session", ""), client)
    assert client.calls[-1] == ("PATCH", "/api/schedules/sch-1", {"session_id": ""})
    _run(monkeypatch, _parse("schedule", "update", "sch-1", "--title", "x"), client)
    assert client.calls[-1] == ("PATCH", "/api/schedules/sch-1", {"title": "x"})


def test_schedule_list_shows_the_target_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    review = {"id": "sch-a", "enabled": True, "when": "每周一 10:00", "title": "评审"}
    daily = {"id": "sch-b", "enabled": True, "when": "每天 09:00", "title": "日报"}
    client.get = lambda path, **params: {  # type: ignore[method-assign]
        "items": [{**review, "session_id": "dm-review"}, daily]
    }
    out = io.StringIO()
    with redirect_stdout(out):
        _run(monkeypatch, _parse("schedule", "list"), client)
    first, second = out.getvalue().splitlines()
    assert first.endswith("评审  → dm-review")
    assert "→" not in second
