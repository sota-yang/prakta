"""What the daemon reports about its machine in ``hello``."""

from __future__ import annotations

import platform
import socket
from pathlib import Path
from typing import Any

from prakta_machine import __version__

_OS_NAMES = {"Darwin": "macOS"}


def machine_info() -> dict[str, Any]:
    system = platform.system()
    return {
        "daemon_version": __version__,
        "hostname": socket.gethostname(),
        "os": _OS_NAMES.get(system, system),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "home": str(Path.home()),
    }
