"""What a demo instance runs with besides the real blocks: the replay model,
tool steps answered from the world, workers that replay world sessions, and
channel senders that record instead of reaching Telegram or Feishu.

:func:`prepare` goes before ``container.start()`` (noeta builds its agents
with the extension then); :func:`connect` after it (it replaces the channel
senders the plugins registered at start).
"""

from __future__ import annotations

import asyncio
import json
import shlex
from collections import deque
from collections.abc import Sequence
from typing import Any, ClassVar

from noeta import Extension, TaskView, ToolContext, ToolOutput, text_output
from noeta.core.types import Text

import prakta_sdk
from prakta.app import Container
from prakta_demo.demo_worker import DemoWorker, demo_workers
from prakta_demo.replay import MODEL
from prakta_demo.setup import demo_models
from prakta_demo.world import load

#: The channels of the chat plugins, and the plugin each comes from.
CHANNELS = {
    "telegram": "telegram",
    "telegram_own": "telegram_own",
    "feishu": "feishu",
    "feishu_own": "feishu",
}
#: The plugins the demo turns on; the other would reach the owner's own account.
ENABLED = ("telegram", "feishu")


class Steps:
    """World tool steps the replay model is about to call, with the output
    each one returns (in call order per identical call)."""

    def __init__(self) -> None:
        self._outputs: dict[str, deque[str]] = {}
        self.commands: dict[str, deque[str]] = {}
        #: Shell commands the world shows still running: they never return.
        self.live: set[str] = set()

    @staticmethod
    def key(name: str, arguments: dict[str, Any]) -> str:
        return json.dumps([name, arguments], sort_keys=True, ensure_ascii=False)

    def add(self, name: str, arguments: dict[str, Any], output: str) -> None:
        self._outputs.setdefault(self.key(name, arguments), deque()).append(output)
        if name == "Bash":
            self.commands.setdefault(str(arguments["command"]), deque()).append(output)

    def take(self, name: str, arguments: dict[str, Any]) -> str | None:
        outputs = self._outputs.get(self.key(name, arguments))
        return outputs.popleft() if outputs else None

    def clear(self) -> None:
        self._outputs.clear()
        self.commands.clear()
        self.live.clear()


STEPS = Steps()


class ReplayTools(Extension):
    """Gives a replayed tool call the world's output, whatever the tool did."""

    name = "demo_replay"

    def __init__(self, steps: Steps) -> None:
        self._steps = steps

    async def after_tool(self, view: Any, call: Any, output: ToolOutput) -> ToolOutput:
        recorded = self._steps.take(str(call.name), dict(call.input or {}))
        if recorded is None:
            return output
        return ToolOutput(content=[Text(text=recorded or "(no output)")])


class StartsWorkers(Extension):
    """The world's Bots start Workers right in their chats, as Prakta once
    let them; there ``start_worker`` is not offered, so they get this."""

    name = "demo_workers"

    def __init__(self, container: Container) -> None:
        self._tool = StartWorker(container)

    def tools(self, view: TaskView) -> list[Any]:
        return [self._tool]


class StartWorker:
    name = "demo_start_worker"
    description = "Start a Worker from a chat of the demo world."
    input_schema: ClassVar[dict[str, Any]] = {"type": "object"}
    read_only = False
    clearable = False

    def __init__(self, container: Container) -> None:
        self._container = container

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        conversation = await self._container.routing.conversation(ctx.task_id)
        started_by = {
            "kind": "agent",
            "id": conversation["agent_id"],
            "task_id": ctx.task_id,
            "call_id": ctx.call_id,
            "text": str(input["prompt"]),
        }
        session_id = await self._container.workers.start(
            **input, started_by=started_by, conversation_id=conversation["id"]
        )
        return text_output(f"started {session_id}")


class ReplayEnv:
    """Runs a replayed shell command as ``printf`` of its world output, so a
    world command (``lark-cli im +send …``) never reaches a real CLI."""

    def __init__(self, inner: Any, steps: Steps) -> None:
        self._inner = inner
        self._steps = steps

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def run(self, argv: Sequence[str], **kwargs: Any) -> Any:
        if any(command in arg for command in self._steps.live for arg in argv):
            # The world shows this command mid-run: it stays running (until
            # the server stops), so its turn stays live in the shell.
            await asyncio.Event().wait()
        return await self._inner.run([self._replace(arg) for arg in argv], **kwargs)

    def _replace(self, arg: str) -> str:
        for command, outputs in self._steps.commands.items():
            if command and command in arg:
                output = outputs[0] if outputs else ""
                arg = arg.replace(command, f"printf %s {shlex.quote(output)}")
        return arg


class RecordingSender:
    """A channel sender keeping what agents post (the demo has no accounts)."""

    supports_reply_to = True
    supports_mentions = True

    def __init__(self, name: str) -> None:
        self.name = name
        self.owner_account = name.endswith("_own")
        self.sent: list[prakta_sdk.OutboundMessage] = []

    async def send(self, msg: prakta_sdk.OutboundMessage) -> str:
        self.sent.append(msg)
        return f"{self.name}-{len(self.sent)}"


def prepare(container: Container, *, hold_ends: bool = False) -> dict[str, DemoWorker]:
    """Wire the demo into a container that has not started yet; returns the
    replaying workers by world worker id."""
    container.models.add_source(demo_models(load()))
    container.noeta_host.register_extension(lambda: StartsWorkers(container))
    container.noeta_host.register_extension(lambda: ReplayTools(STEPS))
    container.noeta_host.wrap_exec_env(lambda _state, env: ReplayEnv(env, STEPS))
    workers = demo_workers(hold_ends=hold_ends)
    for worker in workers.values():
        container.workers.use_worker(worker)

    async def agent_of(root_task_id: str) -> str:
        return (await container.noeta_host.task_row(root_task_id)).agent

    MODEL.bind(agent_of)
    canned = load().get("canned_replies") or {}
    MODEL.canned = {str(k): str(v) for k, v in canned.items()}
    return workers


async def connect(container: Container) -> dict[str, RecordingSender]:
    """After start: recording senders in place of the chat plugins' own."""
    # Turned on now: turned on later they would put their own senders back.
    for name in ENABLED:
        await container.plugins.enable(name)
    senders = {name: RecordingSender(name) for name in CHANNELS}
    for name, sender in senders.items():
        await container.routing.register_channel(name, sender, plugin=CHANNELS[name])
    return senders
