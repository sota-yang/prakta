"""Seed step: Sessions that no conversation started: the owner's own Claude
Code session in a terminal, shown read-only while it runs.
"""

from __future__ import annotations

import time
from typing import Any

from prakta_demo.world import Seed


def _terminal_sessions(seed: Seed) -> list[dict[str, Any]]:
    return [s for s in seed.world["worker_sessions"] if s.get("started_by") == "owner_in_terminal"]


async def seed(seed: Seed) -> None:
    workers = seed.container.workers
    for session in _terminal_sessions(seed):
        first = next(e for e in session["events"] if e["kind"] == "owner.say")
        seed.marks.append((time.time(), str(first.get("at") or session.get("time_at") or "")))
        worker = seed.workers[str(session.get("worker") or "cc")]
        session_id = await workers.start(
            worker.name,
            project_id=seed.real(str(session["project_id"])),
            branch=str(session["branch"]),
            title=str(session.get("title") or session["branch"]),
            # Selection by branch; keep the prompt free of routing tags.
            prompt=str(first["text"]),
            started_by={"kind": "terminal", "id": "owner"},
        )
        seed.ids[str(session["id"])] = session_id
    await name_things(seed)


async def _session_of(seed: Seed, world_id: str) -> tuple[str, str] | None:
    """The real (session id, kind) of a world conversation or worker session."""
    if world_id in seed.ids and any(c["id"] == world_id for c in seed.world["conversations"]):
        return seed.ids[world_id], "conversation"
    world = next((s for s in seed.world["worker_sessions"] if s["id"] == world_id), None)
    if world is None:
        return None
    for session in await seed.container.workers.list_sessions():
        if session["branch"] == world["branch"] and world_id in str(session.get("title") or ""):
            return str(session["id"]), "worker"
    matches = [
        s for s in await seed.container.workers.list_sessions() if s["branch"] == world["branch"]
    ]
    return (str(matches[0]["id"]), "worker") if matches else None


async def name_things(seed: Seed) -> None:
    """Things get the short task names the world shows ("修 502")."""
    things = seed.container.things
    for world_thing in seed.world["things"]:
        for world_session in world_thing.get("sessions") or []:
            found = await _session_of(seed, str(world_session))
            if found is None:
                continue
            thing_id = await things.thing_for(*found)
            if thing_id:
                await things.set_title(thing_id, str(world_thing["title"]))
                seed.ids[str(world_thing["id"])] = thing_id
                break
