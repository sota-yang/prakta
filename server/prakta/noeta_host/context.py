"""What a past model call was sent, put together again from the task's log.

noeta rebuilds the next request of a task by folding its log
(``Runtime.preview``); a past one is the same fold, stopped at that call. The
messages are therefore those of the time. The system prompt and the tools are
not in the log: they are the Bot's as it is now.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from noeta.core.events import Compacted, ExtensionRecorded, ModelCalled, Recorded
from noeta.core.extension import ContextPart as PromptPart
from noeta.core.loop.request import request_tools
from noeta.core.models import model_limits
from noeta.core.runner.runtime import Runtime
from noeta.core.runner.task import TaskRun
from noeta.core.store import Claim
from noeta.core.types import Image, Message, Text, Thinking, ToolResult, ToolUse
from noeta.plugins.compaction.clearing import PLACEHOLDER
from noeta.plugins.compaction.estimate import block_tokens, text_tokens
from noeta.plugins.instructions.extension import LABELS, PREAMBLE, REREAD_HEAD
from noeta.plugins.instructions.files import MEMORY

from .values import CallContext, ContextPart

#: A file shown in an instructions message: its path, what it is, its text.
_FILE = re.compile(
    rf"^(\S[^\n]*?) \(({'|'.join(map(re.escape, LABELS.values()))})\):\n\n", re.MULTILINE
)


async def context_at(
    runtime: Runtime, task_id: str, seq: int, window_of: Callable[[str], int | None]
) -> CallContext:
    """The parts of the model call recorded at ``seq``, in the order they were
    sent; ``window_of`` says how many tokens a model takes. Raises ``KeyError``
    when there is no such call or its Bot is gone."""
    found = await runtime.store.read(task_id, after=seq - 1, limit=1)
    called = found[0].event if found and found[0].seq == seq else None
    if not isinstance(called, ModelCalled):
        raise KeyError(f"{task_id}:{seq}")
    log = _LogBefore(runtime.store, task_id, seq)
    run = TaskRun(runtime, Claim(task_id=task_id, worker=runtime.worker, epoch=0, lease_until=0.0))
    run.store = log  # type: ignore[assignment]
    await run.load()
    if run.agent is None:
        raise KeyError(f"no Bot {run.state.agent!r}")
    known = window_of(called.model)
    return CallContext(
        model=called.model,
        window=known or model_limits(called.model)[0],
        window_known=known is not None,
        parts=(*_prompt(run), *_tools(run), *_messages(run, log.records)),
    )


class _LogBefore:
    """A noeta store whose log of one task ends before ``seq``. It has no fold
    snapshots, which may be newer, and keeps what was read."""

    snapshot = None
    put_snapshot = None

    def __init__(self, store: Any, task_id: str, seq: int) -> None:
        self._store = store
        self._task_id = task_id
        self._seq = seq
        self.records: list[Recorded] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    async def read(self, task_id: str, *args: Any, **kwargs: Any) -> list[Recorded]:
        records = await self._store.read(task_id, *args, **kwargs)
        if task_id == self._task_id:
            records = [r for r in records if r.seq < self._seq]
        self.records += records
        return records


def _prompt(run: TaskRun) -> Iterator[ContextPart]:
    agent, view = run.agent, run.view()
    assert agent is not None
    base = [run.identity, run.state.prompt(f"system/{agent.name}", agent.system_prompt)]
    yield _part("instructions", "", "\n\n".join(t for t in base if t))
    for ext in run.exts:
        added: Sequence[PromptPart] = ext.context(view)
        for part in added:
            yield _part("memory" if ext.name == "memory" else "instructions", ext.name, part.text)


def _tools(run: TaskRun) -> Iterator[ContextPart]:
    offer = run.tool_offer(run.view())
    for tool in request_tools(
        offer.tools,
        offer.withheld,
        offer.entries,
        lambda t, text: run.state.prompt(f"tool/{t.name}", text),
        plain=offer.plain,
    ):
        schema = json.dumps(tool.input_schema, ensure_ascii=False, indent=2)
        yield ContextPart(
            "tools",
            tool.name,
            text_tokens(tool.name + tool.description + json.dumps(tool.input_schema)),
            f"{tool.description}\n\n{schema}",
        )


def _messages(run: TaskRun, records: Sequence[Recorded]) -> Iterator[ContextPart]:
    notes: dict[str, tuple[str, Any, str]] = {}
    summaries: set[str] = set()
    for event in (r.event for r in records):
        if isinstance(event, ExtensionRecorded) and event.message is not None:
            data = event.data if isinstance(event.data, dict) else {}
            notes[event.message.text] = (event.extension, event.kind, str(data.get("name") or ""))
        elif isinstance(event, Compacted):
            summaries.add(event.summary)
    cleared = frozenset(getattr(run.state.ext.get("compaction"), "cleared", ()))
    called: dict[str, str] = {}
    for message in run.state.messages:
        text = message.text
        if message.role == "assistant":
            called.update({use.id: use.name for use in message.tool_uses})
            yield _whole("replies", "", message)
        elif any(isinstance(b, ToolResult) for b in message.content):
            yield from _said(message, called, cleared)
        elif text in summaries:
            yield _whole("summary", "", message)
        elif text.startswith((PREAMBLE, REREAD_HEAD)):
            yield from _instructions(text)
        elif text in notes:
            extension, kind, name = notes[text]
            if extension in ("memory", "skills"):
                yield _whole(extension, name, message)
            elif (extension, kind) == ("compaction", "restored_sent"):
                yield _whole("files", "", message)
            else:
                yield _whole("notes", f"{extension}/{kind}", message)
        elif message.role == "system":
            yield _whole("notes", "", message)
        else:
            yield from _said(message, called, cleared)


def _instructions(text: str) -> Iterator[ContextPart]:
    """The files of one instructions message; the note above them goes with
    the first."""
    found = list(_FILE.finditer(text))
    if not found:
        yield _part("instructions", "", text)
        return
    starts = [0, *(m.start() for m in found[1:]), len(text)]
    for file, start, end in zip(found, starts, starts[1:], strict=False):
        kind = "memory" if file[2] == LABELS[MEMORY] else "instructions"
        yield _part(kind, file[1], text[start:end].rstrip())


def _said(
    message: Message, called: dict[str, str], cleared: frozenset[str]
) -> Iterator[ContextPart]:
    """What came from outside the Bot: tool results, each under its tool, and
    messages."""
    results = [b for b in message.content if isinstance(b, ToolResult)]
    for result in results:
        name = called.get(result.call_id, "")
        if result.call_id in cleared:
            yield _part("results", name, PLACEHOLDER)
        else:
            yield ContextPart("results", name, block_tokens(result), _shown(result))
    rest = [b for b in message.content if not isinstance(b, ToolResult)]
    if rest:
        # Text beside results is noeta's: the marker of a loaded tool, a refusal.
        yield ContextPart(
            "notes" if results else "messages",
            "",
            sum(map(block_tokens, rest)),
            "\n\n".join(map(_shown, rest)),
        )


def _part(kind: str, name: str, text: str) -> ContextPart:
    return ContextPart(kind, name, text_tokens(text), text)


def _whole(kind: str, name: str, message: Message) -> ContextPart:
    return ContextPart(
        kind,
        name,
        sum(map(block_tokens, message.content)),
        "\n\n".join(filter(None, map(_shown, message.content))),
    )


def _shown(block: Any) -> str:
    if isinstance(block, (Text, Thinking)):
        return block.text
    if isinstance(block, ToolUse):
        return f"{block.name} {json.dumps(block.input, ensure_ascii=False, indent=2)}"
    if isinstance(block, ToolResult):
        return "\n\n".join(map(_shown, block.content))
    return "[image]" if isinstance(block, Image) else f"[{getattr(block, 'type', 'block')}]"
