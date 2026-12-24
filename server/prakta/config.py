"""Process configuration from the environment.

``PRAKTA_HOME`` (default ``~/.prakta``) holds the secrets file and, unless
``PRAKTA_DATA_DIR`` says otherwise, the data dir (Decisions 7, 12).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATABASE_URL = "postgresql://localhost/prakta"
SECRETS_FILE_NAME = "secrets.json"


def database_url() -> str:
    """The Postgres DSN Prakta uses.

    ``PRAKTA_DATABASE_URL`` wins. The test runner exports
    ``PRAKTA_TEST_DATABASE_URL``; accepting it here lets the real ``prakta
    serve`` subprocess in the e2e gate migrate the same test database. Then
    ``database_url`` in the secrets file, where ``prakta install`` saves it:
    it may carry a password, and agent shells inherit the server's
    environment but are denied the secrets file.
    """
    return (
        os.environ.get("PRAKTA_DATABASE_URL")
        or os.environ.get("PRAKTA_TEST_DATABASE_URL")
        or _saved_database_url(secrets_path())
        or DEFAULT_DATABASE_URL
    )


def _saved_database_url(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ""
    except json.JSONDecodeError as exc:
        # The message names the position only; the content holds secrets.
        raise ValueError(f"the secrets file {path} is not valid JSON (line {exc.lineno})") from None
    value = data.get("database_url") if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


def home_dir() -> Path:
    """``PRAKTA_HOME`` or ``~/.prakta``."""
    value = os.environ.get("PRAKTA_HOME")
    return Path(value).expanduser() if value else Path.home() / ".prakta"


#: What the commands a Bot or a Worker runs find in their environment: where
#: this server answers, its own ``prakta``, and the session they run for.
URL_ENV = "PRAKTA_URL"
CLI_ENV = "PRAKTA_CLI"
CONVERSATION_ENV = "PRAKTA_CONVERSATION_ID"


def received_dir() -> Path:
    """Parent of each conversation's folder of files that came with its chat
    messages."""
    return home_dir() / "received"


def data_dir() -> Path:
    """``PRAKTA_DATA_DIR`` or ``<home>/data``."""
    value = os.environ.get("PRAKTA_DATA_DIR")
    return Path(value).expanduser() if value else home_dir() / "data"


def secrets_path() -> Path:
    """``PRAKTA_SECRETS_FILE`` or ``<home>/secrets.json``; never inside the data dir."""
    value = os.environ.get("PRAKTA_SECRETS_FILE")
    return Path(value).expanduser() if value else home_dir() / SECRETS_FILE_NAME


def work_dir() -> Path:
    """Parent of each agent's working directory (``<work_dir>/<agent id>``).

    Kept outside the data dir: a sandboxed agent may write its working
    directory, but in the data dir only its own ``memory/`` (Decision 13).
    """
    value = os.environ.get("PRAKTA_WORK_DIR")
    return Path(value).expanduser() if value else home_dir() / "work"


@dataclass(frozen=True, slots=True)
class Config:
    """Paths and the database URL one Prakta process runs with."""

    database_url: str
    home: Path
    data_dir: Path
    secrets_path: Path
    work_dir: Path

    @classmethod
    def from_env(cls) -> Config:
        config = cls(
            database_url=database_url(),
            home=home_dir(),
            data_dir=data_dir(),
            secrets_path=secrets_path(),
            work_dir=work_dir(),
        )
        # Agent tools may read the data dir; the secrets file must stay out of it.
        if config.secrets_path.resolve().is_relative_to(config.data_dir.resolve()):
            raise ValueError(
                f"the secrets file {config.secrets_path} must not be inside the data dir "
                f"{config.data_dir}; set PRAKTA_DATA_DIR elsewhere"
            )
        return config
