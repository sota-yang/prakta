"""``prakta-machine install``: join a server (optional), then run the daemon as a
systemd user service. Idempotent; ``--dry-run`` prints each step instead."""

from __future__ import annotations

import os
import pwd
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from prakta_machine import paths

UNIT = "prakta-machine.service"
HEADER = "# Written by `prakta-machine install`; re-run it instead of editing this file.\n"
#: A user unit does not read the shell profile: workers find claude, codex
#: and git through PATH, and reach their APIs through the proxy.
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

Command = Callable[[Sequence[str]], int]


def _exec_word(arg: str) -> str:
    arg = arg.replace("%", "%%").replace("$", "$$")
    if _PLAIN.match(arg):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'


def unit(executable: Path, env_path: Path) -> str:
    return f"""{HEADER}
[Unit]
Description=Prakta machine daemon
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStart={_exec_word(str(executable))} run
EnvironmentFile={str(env_path).replace("%", "%%")}
Restart=always
RestartSec=5
# Each run lives under its own supervisor in its own session; only the daemon
# stops with the unit, so restarting or upgrading it never kills a worker.
KillMode=process

[Install]
WantedBy=default.target
"""


def env_file(environ: Mapping[str, str]) -> str:
    lines = [HEADER.rstrip("\n")]
    for key in CAPTURED:
        if value := environ.get(key):
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            lines.append(f'{key}="{escaped}"')
    return "\n".join(lines) + "\n"


def units_dir(environ: Mapping[str, str]) -> Path:
    config = environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config) / "systemd" / "user"


def env_path() -> Path:
    return paths.state_root() / "machine" / "env"


def _systemctl(args: Sequence[str]) -> int:
    return subprocess.run(["systemctl", "--user", *args], check=False).returncode


def _write(path: Path, text: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _same(path: Path, text: str) -> bool:
    try:
        return path.read_text(encoding="utf-8") == text
    except FileNotFoundError:
        return False


def install(
    *,
    join: Callable[[], int] | None,
    dry_run: bool = False,
    environ: Mapping[str, str] | None = None,
    executable: Path | None = None,
    systemctl: Command = _systemctl,
    echo: Callable[[str], None] = print,
) -> int:
    """Run ``join`` when given, write the unit and its environment file, and
    (re)start the service. Returns an exit code."""
    environ = os.environ if environ is None else environ
    # Not resolved: the console script sits next to this environment's interpreter.
    executable = executable or Path(sys.executable).parent / "prakta-machine"
    say = (lambda step: echo(f"would {step}")) if dry_run else (lambda step: echo(f"==> {step}"))

    changed = False
    if join is not None:
        say("join the server")
        if not dry_run and (code := join()) != 0:
            return code
        changed = True
    files = {
        env_path(): (env_file(environ), 0o600),
        units_dir(environ) / UNIT: (unit(executable, env_path()), 0o644),
    }
    for path, (text, mode) in files.items():
        if _same(path, text):
            continue
        changed = True
        say(f"write {path}")
        if dry_run:
            if path.name == UNIT:
                echo("".join(f"    {line}\n" for line in text.splitlines()).rstrip())
        else:
            _write(path, text, mode)

    steps = [["daemon-reload"]] if changed else []
    steps += [["enable", UNIT], ["restart" if changed else "start", UNIT]]
    for step in steps:
        say("run systemctl --user " + " ".join(step))
        if not dry_run and (code := systemctl(step)) != 0:
            echo(f"prakta-machine: systemctl --user {' '.join(step)} failed (exit {code})")
            return code
    user = pwd.getpwuid(os.getuid()).pw_name
    if not Path("/var/lib/systemd/linger", user).exists():
        echo(
            f"hint: services stop when you log out; run `loginctl enable-linger {user}` "
            "to keep the daemon running"
        )
    return 0
