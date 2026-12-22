"""What the ops steps share: paths, the runner, the clock and the health check."""

from __future__ import annotations

import asyncio
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from prakta.config import DEFAULT_DATABASE_URL, Config

from . import versions
from .runner import Clock, Runner

HealthCheck = Callable[[str], Awaitable[bool]]


async def http_health(url: str) -> bool:
    """Whether ``GET <url>/api/health`` answers 200 (never through a proxy)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get() -> bool:
        try:
            with opener.open(f"{url}/api/health", timeout=2) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False

    return await asyncio.to_thread(get)


@dataclass(slots=True)
class Context:
    config: Config
    runner: Runner
    clock: Clock
    source: versions.Source
    environ: Mapping[str, str]
    units_dir: Path
    health: HealthCheck

    systemctl = ("systemctl", "--user")

    @property
    def ops_dir(self) -> Path:
        return self.config.home / "ops"

    @property
    def install_record(self) -> Path:
        """Port, container and the last version that passed its health check."""
        return self.ops_dir / "install.json"

    @property
    def upgrade_record(self) -> Path:
        """The last upgrade: previous and target version, its backup, its status."""
        return self.ops_dir / "upgrade.json"

    @property
    def env_path(self) -> Path:
        return self.config.home / "prakta.env"

    @property
    def database_configured(self) -> bool:
        return self.config.database_url != DEFAULT_DATABASE_URL

    async def wait_healthy(self, url: str, timeout: float, interval: float = 1.0) -> bool:
        deadline = self.clock.monotonic() + timeout
        while True:
            if await self.health(url):
                return True
            if self.clock.monotonic() >= deadline:
                return False
            await self.clock.sleep(interval)

    async def current_version(self) -> versions.Version:
        return await versions.current_version(self.runner, self.source)

    async def install_daemon(self) -> None:
        await versions.install_daemon(self.runner, self.source)

    async def daemon_executable(self) -> Path:
        return await versions.daemon_executable(self.runner)
