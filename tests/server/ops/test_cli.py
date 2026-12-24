"""CLI parsing and the join URL's external-origin validation."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from prakta.api import ApiError, server_url_from_request
from prakta.server_cli import build_parser


def test_restore_defaults_to_a_confirmation_gate() -> None:
    args = build_parser().parse_args(["restore", "/backups/20261220T120000Z"])

    assert args.command == "restore"
    assert args.backup == "/backups/20261220T120000Z"
    assert args.yes is False
    assert args.dry_run is False
    assert args.timeout == 60.0


def test_restore_accepts_yes_dry_run_manifest_and_timeout() -> None:
    args = build_parser().parse_args(
        [
            "restore",
            "/backups/20261220T120000Z/manifest.json",
            "--yes",
            "--dry-run",
            "--timeout",
            "12.5",
        ]
    )

    assert args.yes is True
    assert args.dry_run is True
    assert args.timeout == 12.5


def test_ops_status_json_flag() -> None:
    text = build_parser().parse_args(["ops", "status"])
    as_json = build_parser().parse_args(["ops", "status", "--json"])

    assert text.ops_command == "status"
    assert text.json is False
    assert as_json.json is True


def request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/machines",
            "root_path": "",
            "scheme": "http",
            "server": ("127.0.0.1", 7820),
            "query_string": b"",
            "headers": [],
        }
    )


def test_join_server_url_keeps_only_an_external_origin() -> None:
    assert server_url_from_request(request(), "https://prakta.example:8443/") == (
        "https://prakta.example:8443"
    )
    assert (
        server_url_from_request(request(), "  http://192.0.2.10:7820  ") == "http://192.0.2.10:7820"
    )
    assert server_url_from_request(request(), "") == "http://127.0.0.1:7820"


@pytest.mark.parametrize(
    "value",
    [
        "127.0.0.1:7820",
        "ftp://prakta.example",
        "http://prakta.example/path",
        "http://prakta.example?x=1",
        "http://user:pass@prakta.example",
        "http://prakta.example:bad",
    ],
)
def test_join_server_url_rejects_unusable_or_ambiguous_values(value: str) -> None:
    with pytest.raises(ApiError, match="server_url"):
        server_url_from_request(request(), value)
