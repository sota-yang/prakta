"""Seed step: the world's tasks, opened by the owner and worked on by their
Bots with the replay model: what each handed over, the Worker one of them
started and the question it waits on.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from prakta_demo.replay import MODEL
from prakta_demo.runtime import STEPS
from prakta_demo.world import Seed

SETTLE_TIMEOUT = 60.0


def _queue(seed: Seed, task: dict[str, Any]) -> None:
    """What the Bot does in the task, call by call."""
    agent = str(task["agent_id"])
    for step in task.get("steps") or []:
        arguments = {"command": str(step["args"])}
        STEPS.add("Bash", arguments, str(step["output"]))
        MODEL.call("Bash", arguments, agent=agent)
    if task.get("worker_session"):
        session = next(
            s for s in seed.world["worker_sessions"] if s["id"] == task["worker_session"]
        )
        worker = seed.workers[str(session["worker"])]
        worker.release(str(session["id"]))
        start = {
            "worker": worker.name,
            "project": seed.real(str(session["project_id"])),
            "branch": str(session["branch"]),
            "title": str(session["title"]),
            "prompt": str(session["events"][0]["text"]),
        }
        MODEL.call("start_worker", start, str(task.get("start_say") or ""), agent=agent)
    MODEL.say(str(task["say"]), agent=agent)
    if ask := task.get("ask"):
        # Asked in the turn the Worker's report wakes.
        question = {
            "question": ask["question"],
            "header": ask["title"],
            "options": [{"label": option, "description": ""} for option in ask["options"]],
            "facts": ask["facts"],
        }
        MODEL.call("ask_owner", question, agent=agent)
        MODEL.say("", agent=agent)


async def _settled(seed: Seed, task_id: str) -> None:
    deadline = time.monotonic() + SETTLE_TIMEOUT
    while MODEL.pending() or (await seed.container.tasks.get(task_id))["state"] == "running":
        if MODEL.errors or time.monotonic() > deadline:
            raise RuntimeError(f"task {task_id} did not settle: {MODEL.errors}")
        await asyncio.sleep(0.05)


async def _bytes(text: str) -> AsyncIterator[bytes]:
    yield text.encode()


async def seed(seed: Seed) -> None:
    """Needs what ``chats`` needs."""
    MODEL.strict = True
    try:
        for task in seed.world["tasks"]:
            seed.marks.append((time.time(), str(task["at"])))
            _queue(seed, task)
            project = str(task.get("project_id") or "")
            opened = await seed.container.tasks.open(
                str(task["text"]),
                agent_id=str(task["agent_id"]),
                title=str(task["title"]),
                project_id=seed.real(project) if project else "",
            )
            task_id = str(opened["id"])
            seed.ids[str(task["id"])] = task_id
            await _settled(seed, task_id)
            if output := task.get("output"):
                await seed.container.outputs.add(
                    task_id, str(output["name"]), _bytes(str(output["text"]))
                )
            if task.get("seen"):
                await seed.container.tasks.update(task_id, seen=True)
    finally:
        MODEL.strict = False
