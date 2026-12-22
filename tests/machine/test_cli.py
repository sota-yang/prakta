from importlib.metadata import version
from pathlib import Path

import pytest

from prakta_machine.cli import main
from prakta_machine.client import websocket_url


def test_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["--version"])
    assert exited.value.code == 0
    assert capsys.readouterr().out == f"prakta-machine {version('prakta-machine')}\n"


def test_run_without_credentials_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(SystemExit) as exited:
        main(["run"])
    assert exited.value.code == 2
    assert "not joined" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("server", "url"),
    [
        ("http://host:7820", "ws://host:7820/machine/ws"),
        ("https://prakta.example/", "wss://prakta.example/machine/ws"),
        ("https://example.com/prakta", "wss://example.com/prakta/machine/ws"),
        ("ws://host:1/machine/ws", "ws://host:1/machine/ws"),
    ],
)
def test_websocket_url(server: str, url: str) -> None:
    assert websocket_url(server) == url
