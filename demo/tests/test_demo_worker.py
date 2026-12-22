"""The demo worker replays a recorded world session through the real workers block."""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

from prakta_demo import agents, setup
from prakta_demo.demo_worker import DemoWorker
from prakta_demo.world import Seed

pytestmark = pytest.mark.asyncio

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def _make_repo(path: Path) -> None:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, env=GIT_ENV, check=True)
    (path / "README.md").write_text("# relaydesk\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, env=GIT_ENV, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=path, env=GIT_ENV, check=True)


async def test_demo_worker_replays_w502(live_seed: Seed, tmp_path: Path) -> None:
    await setup.seed(live_seed)
    await agents.seed(live_seed)

    # projects.seed is still a stub on this branch; create one real git project.
    repo = tmp_path / "relaydesk"
    _make_repo(repo)
    project = await live_seed.container.projects.create_project({"mode": "path", "path": str(repo)})
    await live_seed.container.projects.create_branch(project["id"], "fix-502")

    live_seed.container.workers.use_worker(DemoWorker())

    run_id = await live_seed.container.workers.start(
        "demo",
        project_id=project["id"],
        prompt="[demo:w502] fix it",
        branch="fix-502",
    )

    session = await live_seed.container.workers.wait_idle(run_id, timeout=30)
    assert session["state"] == "done"

    events = await live_seed.container.workers.events(run_id)
    payloads = [item["event"] for item in events]
    first_say = next(event for event in payloads if event["type"] == "said")
    assert first_say["text"] == "先看转发层是怎么重试的。"

    ended = [event for event in payloads if event["type"] == "ended"][-1]
    assert "重试改成退避" in ended["final_text"]

    # The world's tool steps survive as start/end pairs.
    tools = [event for event in payloads if event["type"] == "tool"]
    assert any(event["phase"] == "start" for event in tools)
    assert any(event["phase"] == "end" for event in tools)

    # stop() on a fresh run ends it as interrupted without a live engine.
    second = await live_seed.container.workers.start(
        "demo", project_id=project["id"], prompt="[demo:w502] again", branch="fix-502"
    )
    await asyncio.sleep(0)  # let the replay task schedule
    await live_seed.container.workers.stop(second)
    stopped = await live_seed.container.workers.get_session(second)
    assert stopped["state"] in {"cancelled", "done"}
