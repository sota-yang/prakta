"""The systemd user units and environment file ``prakta install`` writes.

The daemon's ``prakta-machine.service`` is written by ``prakta-machine
install`` (the daemon package cannot import the server).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

SERVER_UNIT = "prakta.service"
MACHINE_UNIT = "prakta-machine.service"
BACKUP_SERVICE = "prakta-backup.service"
BACKUP_TIMER = "prakta-backup.timer"

HEADER = "# Written by `prakta install`; re-run it instead of editing this file.\n"

#: Variables copied from the installing shell: a user unit does not read the
#: shell profile, and workers find their CLIs and git through PATH.
#: The database URL is deliberately absent: agent shells inherit the server's
#: environment, so it lives in the secrets file instead.
CAPTURED = (
    "PATH",
    "LANG",
    "LC_ALL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)

_PLAIN = re.compile(r"^[A-Za-z0-9_@+=:,./-]+$")


def units_dir(environ: Mapping[str, str] | None = None) -> Path:
    """``$XDG_CONFIG_HOME/systemd/user``, where systemd looks for user units."""
    environ = os.environ if environ is None else environ
    config = environ.get("XDG_CONFIG_HOME") or str(Path(environ.get("HOME", "~")) / ".config")
    return Path(config).expanduser() / "systemd" / "user"


def exec_line(argv: Sequence[str | Path]) -> str:
    """``argv`` as a systemd command line (``%`` and ``$`` are specifiers there)."""
    words = []
    for arg in map(str, argv):
        arg = arg.replace("%", "%%").replace("$", "$$")
        if not _PLAIN.match(arg):
            arg = '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'
        words.append(arg)
    return " ".join(words)


def _specifier_safe(path: Path) -> str:
    return str(path).replace("%", "%%")


def environment(environ: Mapping[str, str], paths: Mapping[str, Path]) -> dict[str, str]:
    """The service environment: :data:`CAPTURED` variables plus Prakta's paths."""
    values = {key: environ[key] for key in CAPTURED if environ.get(key)}
    values.update({key: str(path) for key, path in paths.items()})
    return values


def env_file(values: Mapping[str, str]) -> str:
    """An ``EnvironmentFile=`` body; double-quoted so spaces survive."""
    lines = [HEADER.rstrip("\n")]
    for key, value in values.items():
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        lines.append(f'{key}="{escaped}"')
    return "\n".join(lines) + "\n"


def server_unit(prakta: Path, *, host: str, port: int, env_path: Path) -> str:
    return f"""{HEADER}
[Unit]
Description=Prakta server
After=network-online.target
Wants=network-online.target
# Postgres may still be starting at boot; keep retrying instead of giving up.
StartLimitIntervalSec=0

[Service]
ExecStart={exec_line([prakta, "serve", "--host", host, "--port", str(port)])}
EnvironmentFile={_specifier_safe(env_path)}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def backup_service(prakta: Path, *, env_path: Path) -> str:
    return f"""{HEADER}
[Unit]
Description=Prakta backup

[Service]
Type=oneshot
ExecStart={exec_line([prakta, "backup"])}
EnvironmentFile={_specifier_safe(env_path)}
"""


def backup_timer() -> str:
    return f"""{HEADER}
[Unit]
Description=Prakta daily backup

[Timer]
OnCalendar=daily
RandomizedDelaySec=30m
Persistent=true

[Install]
WantedBy=timers.target
"""
