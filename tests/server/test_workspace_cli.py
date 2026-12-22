from __future__ import annotations

import argparse
import io
import json
from contextlib import redirect_stdout

import pytest

from prakta import cli, workspace_cli


class _Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []

    def get(self, path: str, **params: object) -> object:
        self.calls.append(("GET", path, params))
        if path.endswith("/status"):
            return {
                "id": "p/feat/x",
                "name": "feat/x",
                "title": "额度提示",
                "base": "main",
                "ahead": 2,
                "behind": 0,
                "dirty_count": 1,
                "busy": False,
                "last_commit": {"sha": "abcdef1234567890", "subject": "wip"},
                "pr": {"number": 7, "state": "open", "checks": "running", "url": "https://x/7"},
            }
        return {"items": [{"name": "feat/x", "listed_as": "idle", "title": "额度提示"}]}

    def post(self, path: str, body: object = None, *, timeout: float = 60) -> object:
        self.calls.append(("POST", path, body))
        if path.endswith("/commit"):
            return {"commit": "c0ffee00c0ffee00", "subject": "wip", "files": 3, "branch": {}}
        if path.endswith("/pr"):
            return {"number": 7, "state": "open", "checks": "unknown", "url": "https://x/7"}
        return {"merged": True, "via": "github", "pr_number": 7, "commit": "abc"}

    def patch(self, path: str, body: object = None) -> object:
        self.calls.append(("PATCH", path, body))
        return {"name": "feat/x", "title": (body or {}).get("title") or None}  # type: ignore[union-attr]

    def delete(self, path: str) -> object:
        self.calls.append(("DELETE", path, None))
        return None


def _run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> tuple[_Client, str]:
    client = _Client()
    monkeypatch.setattr(
        workspace_cli, "Client", type("C", (), {"from_env": staticmethod(lambda: client)})
    )
    out = io.StringIO()
    with redirect_stdout(out):
        cli.main(argv)
    return client, out.getvalue()


def test_every_verb_names_the_workspace_by_project_and_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = ["--project", "p", "--branch", "feat/x"]
    base = "/api/projects/p/branches/feat/x"
    client, out = _run(monkeypatch, ["workspace", "status", *ws])
    assert client.calls == [("GET", f"{base}/status", {})]
    assert "额度提示" in out and "PR #7" in out and "ahead 2" in out

    client, out = _run(monkeypatch, ["workspace", "commit", *ws, "-m", "wip"])
    assert client.calls == [("POST", f"{base}/commit", {"message": "wip"})]
    assert "committed 3 file(s)" in out

    client, _ = _run(monkeypatch, ["workspace", "pr", *ws, "--title", "额度"])
    assert client.calls == [("POST", f"{base}/pr", {"title": "额度"})]

    client, out = _run(monkeypatch, ["workspace", "merge", *ws, "--method", "rebase"])
    assert client.calls == [("POST", f"{base}/merge", {"strategy": "rebase"})]
    assert "PR #7" in out

    client, _ = _run(monkeypatch, ["workspace", "rename", *ws, "--title", ""])
    assert client.calls == [("PATCH", base, {"title": ""})]

    client, out = _run(monkeypatch, ["workspace", "delete", *ws])
    assert client.calls == [("DELETE", base, None)]
    assert "deleted workspace feat/x" in out


def test_json_output_is_the_raw_response(monkeypatch: pytest.MonkeyPatch) -> None:
    _, out = _run(
        monkeypatch, ["workspace", "status", "--project", "p", "--branch", "feat/x", "--json"]
    )
    assert json.loads(out)["pr"]["number"] == 7
    _, out = _run(monkeypatch, ["workspace", "list", "--project", "p", "--json"])
    assert json.loads(out)[0]["title"] == "额度提示"


def test_a_merge_with_conflicts_exits_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    client.post = lambda path, body=None, timeout=60: {  # type: ignore[method-assign]
        "merged": False,
        "conflicts": ["a.py"],
    }
    with pytest.raises(workspace_cli.CliError, match=r"a\.py"):
        workspace_cli.merge(client, "p", "b", "squash", False)  # type: ignore[arg-type]


def test_verbs_require_project_and_branch() -> None:
    parser = cli.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["workspace", "commit", "--project", "p", "-m", "x"])
    args = parser.parse_args(["workspace", "merge", "--project", "p", "--branch", "b"])
    assert isinstance(args, argparse.Namespace) and args.method == "squash"
