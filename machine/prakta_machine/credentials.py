"""The daemon's server URL and join token, kept in a 0600 file."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from prakta_machine.paths import credentials_path


@dataclass(frozen=True, slots=True)
class Credentials:
    server: str
    token: str
    machine_id: str = ""


def load(path: Path | None = None) -> Credentials | None:
    target = path or credentials_path()
    try:
        data = json.loads(target.read_text())
    except FileNotFoundError:
        return None
    return Credentials(data["server"], data["token"], data.get("machine_id", ""))


def save(credentials: Credentials, path: Path | None = None) -> Path:
    target = path or credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target.parent, 0o700)
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump(
            {
                "server": credentials.server,
                "token": credentials.token,
                "machine_id": credentials.machine_id,
            },
            handle,
        )
    os.replace(tmp, target)
    return target
