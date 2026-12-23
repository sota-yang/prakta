"""Pure boundary checks for the xdist per-worker database naming in root conftest."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"
_spec = importlib.util.spec_from_file_location("prakta_root_conftest", _CONFTEST)
assert _spec is not None and _spec.loader is not None
conftest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(conftest)


def test_worker_url_appends_worker_id() -> None:
    url = conftest._worker_url(
        "postgresql://postgres@127.0.0.1:55499/prakta_test_c9f6a7b5bb", "gw3"
    )
    assert url == "postgresql://postgres@127.0.0.1:55499/prakta_test_c9f6a7b5bb_gw3"


def test_worker_url_rejects_keyword_dsn() -> None:
    with pytest.raises(ValueError, match="postgresql://"):
        conftest._worker_url("host=127.0.0.1 dbname=prakta_test", "gw0")


def test_worker_url_rejects_missing_database() -> None:
    with pytest.raises(ValueError, match="must name a database"):
        conftest._worker_url("postgresql://postgres@127.0.0.1:55499/", "gw0")


def test_worker_url_rejects_overlong_name() -> None:
    long_db = "d" * 60
    with pytest.raises(ValueError, match="63 bytes"):
        conftest._worker_url(f"postgresql://localhost/{long_db}", "gw15")
