"""The demo world file and the state shared by the seed steps."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from prakta.app import Container

DEFAULT_WORLD = Path(__file__).resolve().parents[2] / "examples" / "demo-world" / "world.json"


def load(path: Path | None = None) -> dict[str, Any]:
    """The world as written by the prototype extraction (see examples/demo-world)."""
    return json.loads((path or DEFAULT_WORLD).read_text())


@dataclass
class Seed:
    """What every seed step gets: the started container, the world data,
    where demo repos live, the world's clock, and ids created so far
    (world id -> real id) so later steps can link to earlier ones."""

    container: Container
    world: dict[str, Any]
    home: Path
    now: datetime
    ids: dict[str, str] = field(default_factory=dict)
    #: The replaying workers by world worker id (``runtime.prepare``).
    workers: dict[str, Any] = field(default_factory=dict)
    #: (wall clock, world time) of each replayed wake, for ``clock``.
    marks: list[tuple[float, str]] = field(default_factory=list)

    def real(self, world_id: str) -> str:
        """The real id created for ``world_id`` (KeyError if not seeded yet)."""
        return self.ids[world_id]


async def settle(seed: Seed, conversation_id: str, *, timeout: float = 60) -> None:
    """Wait until the conversation's current turn is done (waiting or ended)."""
    conversation = await seed.container.routing.conversation(conversation_id)
    await seed.container.noeta_host.wait(str(conversation["current_task_id"]), timeout=timeout)
