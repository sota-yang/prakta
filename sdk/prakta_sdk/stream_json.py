"""The shared stream-json client for Claude Code and the noeta CLI (Decision 17).

Both engines speak the same line-delimited headless protocol
(``-p --input-format stream-json --output-format stream-json``); the
``claude_code`` and ``noeta`` worker plugins build the command line and the
environment, this module drives the process through a :class:`Machine` and
translates its output into the six unified events.

Protocol facts the code relies on (recorded against Claude Code 2.1 and
noeta 1.2.7):

* ``--permission-prompt-tool stdio`` is what routes permission prompts and
  ``AskUserQuestion`` to the host; without it they are silently denied.
* A permission prompt raised after stdin closes fails, and a message the
  engine has not taken in when stdin closes is dropped, so stdin stays open
  until every message written was echoed back (``--replay-user-messages``,
  ``isReplay``) and a final ``result`` followed; closing it ends the process.
* Claude sends one ``assistant`` line per content block repeating the
  reply's ``usage``; noeta one line per reply. Usage is counted once per
  ``message.id``.
* Claude folds a message sent mid-turn into the running turn (one
  ``result``; ``queued_turn_count`` tells when more follow); noeta queues
  it as its own turn with its own ``result``.
* Claude reports API errors as ``subtype="success"`` with
  ``is_error=True``; noeta as ``error_during_execution`` with ``errors``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from .events import (
    Asked,
    AskOption,
    AskQuestion,
    Ended,
    EndedFailure,
    QuotaReset,
    Said,
    Thought,
    Tool,
    Usage,
    WorkerEvent,
)
from .machine import Machine, Process
from .worker import BufferedRun

log = logging.getLogger("prakta_sdk.stream_json")

Dialect = Literal["claude", "noeta"]

#: Answers to a permission ask that deny it; anything else allows.
DENY_WORDS = frozenset({"deny", "denied", "no", "reject", "decline", "cancel"})
#: The code of a machine's error about a process that has ended (``schemas/machine.yaml``).
PROCESS_GONE = "process_dead"
#: Tools that only read. An engine asks before it uses them outside its directory.
READS = frozenset({"Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch"})
#: What a read-only run is told about any other call it would need permission for.
ONLY_READS = (
    "This run only reads, and nobody is asked to allow more. Open files with Read, wherever they "
    "are; search and list with commands that only read, such as rg, inside your directory. If the "
    "work cannot be done that way, say so in your report."
)


@dataclass(frozen=True, slots=True)
class StreamSpec:
    """How to launch one stream-json engine process.

    ``argv`` is the engine command (e.g. ``("claude",)``, possibly behind an
    environment wrapper); the client appends the protocol flags, session
    flags, ``--model`` and then ``extra_args``.
    """

    argv: Sequence[str]
    cwd: str
    env: Mapping[str, str] = field(default_factory=dict)
    #: The first user prompt written to stdin as one user message line.
    prompt: str = ""
    #: Engine session id for ``--session-id``/``--resume``; empty to mint one.
    session_id: str = ""
    resume: bool = False
    model: str = ""
    effort: str = ""
    #: Required: noeta defaults to bypassPermissions when it is omitted.
    permission_mode: str = ""
    #: The run only reads: whatever else needs a permission is refused without
    #: asking anybody. Always so in ``plan`` mode.
    read_only: bool = False
    #: Include ``--include-partial-messages`` (live text deltas).
    partial_messages: bool = True
    extra_args: Sequence[str] = ()
    #: What the plugin has to know again on attach; stored as it is, so no secrets.
    keep: Mapping[str, str] = field(default_factory=dict)

    def command(self, session_id: str, *, resume: bool) -> list[str]:
        if not self.permission_mode:
            raise ValueError("a stream-json worker always needs an explicit permission mode")
        argv = [
            *self.argv,
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-prompt-tool",
            "stdio",
            "--permission-mode",
            self.permission_mode,
            "--replay-user-messages",
        ]
        if self.partial_messages:
            argv.append("--include-partial-messages")
        argv += ["--resume", session_id] if resume else ["--session-id", session_id]
        if self.model:
            argv += ["--model", self.model]
        if self.effort:
            argv += ["--effort", self.effort]
        argv += list(self.extra_args)
        return argv


@dataclass(frozen=True, slots=True)
class ControlAnswer:
    """The host's reply to a ``can_use_tool`` control request."""

    behavior: str  # "allow" | "deny"
    #: For AskUserQuestion: answers keyed by question text.
    answers: Mapping[str, str] = field(default_factory=dict)
    message: str = ""
    updated_input: dict[str, Any] | None = None


#: Called when the process has exited, before :class:`Ended` is emitted; may
#: return session-cumulative usage read from the engine's own files.
FinalUsage = Callable[["StreamJsonClient"], Awaitable[Usage | None]]


class StreamJsonClient(BufferedRun):
    """Drives one Claude Code / noeta session over stream-json.

    One client is one engine session (:attr:`session_id`). The process runs
    while there is work: after the final ``result`` stdin is closed and the
    process exits, which emits :class:`Ended`. :meth:`say` after that
    relaunches the engine with ``--resume`` in the same cwd.
    """

    def __init__(
        self,
        machine: Machine,
        *,
        dialect: Dialect = "claude",
        final_usage: FinalUsage | None = None,
        stop_wait: float = 3.0,
    ) -> None:
        super().__init__()
        self.machine = machine
        self.dialect: Dialect = dialect
        self.model = ""
        self.exit_code: int | None = None
        self._final_usage = final_usage
        self._stop_wait = stop_wait
        self._spec: StreamSpec | None = None
        self._process: Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._asks: dict[str, dict[str, Any]] = {}
        self._stopping = False
        self._reset_process_state()

    # -- lifecycle --------------------------------------------------------

    def _reset_process_state(self) -> None:
        self._prompts = 0
        self._echoes = 0
        self._results = 0
        self._result: dict[str, Any] | None = None
        self._usage_pending: tuple[str, dict[str, Any], str] | None = None
        self._usage_done: set[str] = set()
        self._tool_names: dict[str, str] = {}
        self._api_error = ""
        self._resets_at = ""
        self._stdin_closed = False
        self._stderr: deque[str] = deque(maxlen=20)
        self._line = 0
        self._line_seq = 0

    @property
    def process_id(self) -> str:
        return self._process.id if self._process is not None else ""

    async def start(self, spec: StreamSpec) -> str:
        """Launch the process, write ``spec.prompt`` and return the session id."""
        self._spec = spec
        self.session_id = spec.session_id or self._mint_session_id()
        async with self._lock:
            await self._launch(resume=spec.resume, prompt=spec.prompt)
        return self.session_id

    async def attach(self, spec: StreamSpec, state: Mapping[str, Any], after_line: int = 0) -> None:
        """Resume a run from :meth:`state` after a server restart.

        A state without a process (the run was idle) attaches nothing until
        the next :meth:`say`.
        """
        self._spec = spec
        self.session_id = str(state.get("session_id") or spec.session_id)
        self.model = str(state.get("model") or "")
        process_id = str(state.get("process_id") or "")
        if not process_id or state.get("idle"):
            self.finish()
            return
        self._asks = {str(k): dict(v) for k, v in (state.get("asks") or {}).items()}
        self._prompts = int(state.get("prompts") or 0)
        self._echoes = int(state.get("echoes", self._prompts) or 0)
        self._results = int(state.get("results") or 0)
        self._stdin_closed = bool(state.get("stdin_closed"))
        self._process = await self.machine.reattach(process_id)
        self._reader = asyncio.create_task(self._read(self._process, after_line))

    def state(self) -> dict[str, Any]:
        """Run state for :meth:`attach`. ``launch`` repeats the spec minus its
        environment (which may hold secrets) so a plugin can rebuild it."""
        spec = self._spec
        launch = (
            {
                "cwd": spec.cwd,
                "model": spec.model,
                "effort": spec.effort,
                "permission_mode": spec.permission_mode,
                "read_only": spec.read_only,
                "extra_args": list(spec.extra_args),
                "keep": dict(spec.keep),
            }
            if spec is not None
            else {}
        )
        return {
            "session_id": self.session_id,
            "process_id": self.process_id,
            "model": self.model,
            "asks": self._asks,
            "prompts": self._prompts,
            "echoes": self._echoes,
            "results": self._results,
            "stdin_closed": self._stdin_closed,
            "idle": self.finished,
            "launch": launch,
        }

    def _mint_session_id(self) -> str:
        # noeta session ids are 32 hex characters, Claude's are UUIDs.
        return uuid.uuid4().hex if self.dialect == "noeta" else str(uuid.uuid4())

    async def _launch(self, *, resume: bool, prompt: str) -> None:
        assert self._spec is not None
        self._reset_process_state()
        self._stopping = False
        self.exit_code = None
        self.reopen()
        argv = self._spec.command(self.session_id, resume=resume)
        self._process = await self.machine.spawn(argv, cwd=self._spec.cwd, env=dict(self._spec.env))
        self._reader = asyncio.create_task(self._read(self._process, 0))
        if prompt:
            await self._write_user(prompt)

    # -- host -> engine ---------------------------------------------------

    async def _write(self, message: dict[str, Any]) -> None:
        if self._process is None or self._stdin_closed:
            raise RuntimeError("the engine's input is closed")
        await self._process.write(json.dumps(message, ensure_ascii=False) + "\n")

    async def _write_user(self, text: str) -> None:
        await self._write(
            {
                "type": "user",
                "message": {"role": "user", "content": text},
                "parent_tool_use_id": None,
                "session_id": self.session_id,
            }
        )
        self._prompts += 1
        self._result = None

    async def say(self, text: str) -> None:
        """Send a user message: mid-turn, next turn, or (once the process
        has exited) as the first message of a resumed process."""
        async with self._lock:
            if self._process is not None and not self._stdin_closed:
                await self._write_user(text)
                return
            if self._reader is not None:
                await asyncio.shield(self._reader)
            if self._spec is None:
                raise RuntimeError("this run was never started")
            await self._launch(resume=True, prompt=text)

    send_user = say

    async def configure(self, *, model: str, effort: str) -> None:
        if self._spec is None:
            raise RuntimeError("this run was never started")
        # The process ends with its turn; the next one is launched from the spec.
        self._spec = replace(
            self._spec,
            model=model or self._spec.model,
            effort=effort,
            extra_args=_without_flag(self._spec.extra_args, "--effort"),
        )

    async def answer(self, ask_id: str, answer: str) -> None:
        ask = self._asks.get(ask_id)
        if ask is None:
            raise KeyError(f"no open ask {ask_id!r}")
        if ask.get("kind") == "question":
            reply = ControlAnswer("allow", answers=question_answers(ask.get("input") or {}, answer))
        elif answer.strip().lower() in DENY_WORDS:
            reply = ControlAnswer("deny", message="The owner denied this.")
        else:
            reply = ControlAnswer("allow")
        await self.answer_control(ask_id, reply)

    async def answer_control(self, request_id: str, answer: ControlAnswer) -> None:
        """Reply to a ``can_use_tool`` request."""
        ask = self._asks.pop(request_id, {})
        await self._write(_control_response(request_id, answer, ask.get("input")))
        if self._results > ask.get("results", self._results):
            # The engine had its answer all along and finished meanwhile.
            await self._close_when_idle()

    async def interrupt(self) -> None:
        """Ask the engine to stop the current turn (it stays usable)."""
        await self._write(
            {
                "type": "control_request",
                "request_id": f"host_{uuid.uuid4().hex[:8]}",
                "request": {"subtype": "interrupt"},
            }
        )

    async def stop(self, grace: float = 10.0) -> None:
        """Interrupt, close stdin and terminate the process group."""
        process, reader = self._process, self._reader
        if process is None or reader is None or reader.done():
            return
        self._stopping = True
        async with self._lock:
            if not self._stdin_closed:
                with contextlib.suppress(Exception):
                    await self.interrupt()
                self._stdin_closed = True
                with contextlib.suppress(Exception):
                    await process.close_stdin()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(reader), self._stop_wait)
        await process.stop(grace)
        await reader

    async def wait(self) -> int:
        """Wait until the current process exited; returns its exit code."""
        if self._reader is not None:
            await asyncio.shield(self._reader)
        return self.exit_code if self.exit_code is not None else 0

    # -- engine -> host ---------------------------------------------------

    #: Reserved ordinal band for events emitted while processing a line but
    #: logically produced by an earlier one (the delayed usage flush). Keeps
    #: their identity stable and disjoint from the line's ordinary 0..n
    #: ordinals so overlap replay cannot collide and drop a sibling event.
    CROSS_LINE_SEQ = 10**9

    def _emit(self, event: WorkerEvent, *, line_seq: int | None = None) -> None:
        if line_seq is None:
            line_seq = self._line_seq
            self._line_seq += 1
        self.emit(
            event,
            process_id=self.process_id,
            line=self._line,
            line_seq=line_seq,
        )

    async def _read(self, process: Process, after_line: int) -> None:
        code = -1
        try:
            async for line in process.lines(after_line):
                if line.stream != "stdout":
                    self._stderr.append(line.text)
                    continue
                self._line = line.no
                self._line_seq = 0
                try:
                    message = json.loads(line.text)
                except ValueError:
                    self._stderr.append(line.text)
                    continue
                if isinstance(message, dict):
                    await self._handle(message)
            code = await process.wait()
        except Exception as exc:
            log.exception("stream-json: reading %s failed", process.id)
            self._stderr.append(f"{type(exc).__name__}: {exc}")
        await self._exited(code)

    async def _handle(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "assistant":
            self._assistant(msg)
        elif kind == "user" and msg.get("isReplay"):
            self._echoes += 1
        elif kind == "user":
            self._flush_usage()
            self._user(msg)
        elif kind == "stream_event":
            self._stream_event(msg)
        elif kind == "control_request":
            await self._control_request(msg)
        elif kind == "control_cancel_request":
            self._asks.pop(str(msg.get("request_id") or ""), None)
        elif kind == "result":
            await self._on_result(msg)
        elif kind == "system" and msg.get("subtype") == "init":
            self.session_id = str(msg.get("session_id") or self.session_id)
            self.model = str(msg.get("model") or self.model)
        elif kind == "rate_limit_event":
            info = msg.get("rate_limit_info") or {}
            self._resets_at = _iso_time(info.get("resetsAt")) or self._resets_at

    def _assistant(self, msg: dict[str, Any]) -> None:
        message = msg.get("message") or {}
        message_id = str(message.get("id") or "")
        if self._usage_pending is not None and self._usage_pending[0] != message_id:
            self._flush_usage()
        if msg.get("error"):
            self._api_error = str(msg["error"])
        model = str(message.get("model") or "")
        synthetic = model == "<synthetic>"
        if model and not synthetic:
            self.model = model
        usage = message.get("usage")
        if message_id and isinstance(usage, dict) and not synthetic:
            if message_id not in self._usage_done:
                self._usage_pending = (message_id, usage, model)
        if msg.get("parent_tool_use_id"):
            return  # a subagent's own conversation
        for block in message.get("content") or []:
            block_type = block.get("type")
            if block_type == "text" and block.get("text"):
                self._emit(Said(str(block["text"])))
            elif block_type == "thinking" and block.get("thinking"):
                self._emit(Thought(str(block["thinking"])))
            elif block_type == "tool_use":
                call_id = str(block.get("id") or "")
                name = str(block.get("name") or "")
                self._tool_names[call_id] = name
                arg = block.get("input")
                self._emit(
                    Tool("start", name, arg if isinstance(arg, dict) else {}, call_id=call_id)
                )

    def _flush_usage(self) -> None:
        if self._usage_pending is None:
            return
        message_id, usage, model = self._usage_pending
        self._usage_pending = None
        self._usage_done.add(message_id)
        event = Usage(
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
            cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0),
            model=model,
        )
        if event.input_tokens or event.output_tokens or event.cache_read_tokens:
            self._emit(event, line_seq=self.CROSS_LINE_SEQ)

    def _user(self, msg: dict[str, Any]) -> None:
        if msg.get("parent_tool_use_id"):
            return
        content = (msg.get("message") or {}).get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            call_id = str(block.get("tool_use_id") or "")
            self._emit(
                Tool(
                    "end",
                    self._tool_names.get(call_id, ""),
                    result=_text_of(block.get("content")),
                    is_error=bool(block.get("is_error")),
                    call_id=call_id,
                )
            )

    def _stream_event(self, msg: dict[str, Any]) -> None:
        if msg.get("parent_tool_use_id"):
            return
        event = msg.get("event") or {}
        if event.get("type") != "content_block_delta":
            return
        delta = event.get("delta") or {}
        if delta.get("type") == "text_delta" and delta.get("text"):
            self._emit(Said(str(delta["text"]), partial=True))
        elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
            self._emit(Thought(str(delta["thinking"]), partial=True))

    async def _control_request(self, msg: dict[str, Any]) -> None:
        request_id = str(msg.get("request_id") or "")
        request = msg.get("request") or {}
        if request.get("subtype") != "can_use_tool":
            await self._reply_at_once(
                {
                    "type": "control_response",
                    "response": {
                        "subtype": "error",
                        "request_id": request_id,
                        "error": f"Unsupported control request: {request.get('subtype')}",
                    },
                }
            )
            return
        tool = str(request.get("tool_name") or "")
        raw_input = request.get("input")
        arg: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}
        if tool == "AskUserQuestion":
            questions = _questions(arg)
            asked = Asked(
                ask_id=request_id,
                kind="question",
                questions=questions,
                title=questions[0].question if questions else "Question",
                tool_name=tool,
                arg=arg,
            )
        else:
            spec = self._spec
            if spec is not None and (spec.read_only or spec.permission_mode == "plan"):
                if tool in READS:
                    decided = ControlAnswer("allow")
                else:
                    decided = ControlAnswer("deny", message=ONLY_READS)
                if await self._reply_at_once(_control_response(request_id, decided, arg)):
                    # A run that is attached again may still have it from before.
                    self._asks.pop(request_id, None)
                    return
            asked = Asked(
                ask_id=request_id,
                kind="permission",
                title=_permission_title(tool, request),
                tool_name=tool,
                arg=arg,
            )
        self._asks[request_id] = {
            "tool_name": tool,
            "input": arg,
            "kind": asked.kind,
            "results": self._results,
        }
        self._emit(asked)

    async def _reply_at_once(self, payload: dict[str, Any]) -> bool:
        """Answer the engine without asking anybody. False when it still waits
        for an answer (its machine is away); one that is gone or takes no more
        input waits for nothing, and what it printed is read on."""
        if self._process is None or self._stdin_closed:
            return True
        try:
            await self._write(payload)
        except Exception as exc:  # noqa: BLE001 -- a machine raises errors of its own
            if getattr(exc, "code", "") == PROCESS_GONE:
                return True
            log.warning("stream-json: answering %s failed: %s", self.process_id, exc)
            return False
        return True

    async def _on_result(self, msg: dict[str, Any]) -> None:
        self._flush_usage()
        self._results += 1
        self._result = msg
        await self._close_when_idle()

    async def _close_when_idle(self) -> None:
        """End the input, and with it the process, when nothing is left to do."""
        async with self._lock:
            if self._process is None or self._result is None:
                return
            # Under the lock no write is in flight; a message written but not
            # echoed yet has its answer still to come. An engine that echoed
            # nothing by its first result does not echo at all.
            unechoed = 0 < self._echoes < self._prompts
            if self._stdin_closed or unechoed or self._asks:
                return
            if self.dialect == "claude":
                idle = int(self._result.get("queued_turn_count") or 0) == 0
            else:
                idle = self._results >= self._prompts
            if idle:
                self._stdin_closed = True
                await self._process.close_stdin()

    async def _exited(self, code: int) -> None:
        self._flush_usage()
        self.exit_code = code
        if self._final_usage is not None:
            try:
                usage = await self._final_usage(self)
            except Exception:
                log.exception("stream-json: reading final usage failed")
                usage = None
            if usage is not None:
                self._emit(usage)
        self._asks.clear()
        self._emit(self._ended(code))
        self.finish()

    def _ended(self, code: int) -> Ended:
        if self._result is not None:
            ended = classify_result(self._result, api_error=self._api_error)
            if ended.failure == "quota" and self._resets_at:
                ended = replace(ended, quota=QuotaReset(self._resets_at))
            return replace(ended, exit_code=code)
        failure: EndedFailure = "interrupted" if self._stopping else "error"
        detail = "\n".join(self._stderr).strip()
        # What it printed on the way is no reason when it was stopped.
        message = "stopped" if self._stopping else detail or f"exited with code {code}"
        if failure == "error":
            failure = classify_text(detail) or "error"
        return Ended(failure=failure, message=message, exit_code=code)


# -- translation helpers -------------------------------------------------------


def _control_response(
    request_id: str, answer: ControlAnswer, asked: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The reply to a ``can_use_tool`` request made with the input ``asked``."""
    if answer.behavior == "allow":
        updated = dict((asked if answer.updated_input is None else answer.updated_input) or {})
        if answer.answers:
            updated["answers"] = dict(answer.answers)
        body: dict[str, Any] = {"behavior": "allow", "updatedInput": updated}
    else:
        body = {"behavior": "deny", "message": answer.message or "Denied."}
    return {
        "type": "control_response",
        "response": {"subtype": "success", "request_id": request_id, "response": body},
    }


def classify_text(text: str) -> EndedFailure | None:
    """Failure kind named by an error text, or None when it names none."""
    lower = text.lower()
    if "interrupted" in lower:
        return "interrupted"
    if (
        "401" in lower
        or "authenticat" in lower
        or "unauthorized" in lower
        or "oauth token" in lower
        or "api key" in lower
    ):
        return "auth_expired"
    if (
        "429" in lower
        or "rate limit" in lower
        or "rate_limit" in lower
        or "quota" in lower
        or "hit your limit" in lower
    ):
        return "quota"
    return None


def classify_result(result: Mapping[str, Any], *, api_error: str = "") -> Ended:
    """Map a ``result`` message to :class:`Ended` (branching on ``is_error``)."""
    text = str(result.get("result") or "")
    subtype = str(result.get("subtype") or "")
    if not result.get("is_error") and subtype == "success":
        return Ended(final_text=text)
    errors = [str(e) for e in result.get("errors") or [] if "[ede_diagnostic]" not in str(e)]
    terminal = str(result.get("terminal_reason") or "")
    status = result.get("api_error_status")
    failure: EndedFailure
    if terminal.startswith("aborted"):
        failure = "interrupted"
    elif status == 401 or api_error == "authentication_failed":
        failure = "auth_expired"
    elif status == 429 or api_error == "rate_limit":
        failure = "quota"
    else:
        failure = classify_text(" ".join([text, *errors])) or "error"
    message = text or "; ".join(errors) or subtype or failure
    return Ended(final_text="", failure=failure, message=message)


def question_answers(arg: Mapping[str, Any], answer: str) -> dict[str, str]:
    """AskUserQuestion answers keyed by question text.

    A JSON object answers several questions (keys: question text, header or
    id); a plain string answers every question.
    """
    questions = [q for q in arg.get("questions") or [] if isinstance(q, dict)]
    mapping: dict[str, Any] = {}
    stripped = answer.strip()
    if stripped.startswith("{"):
        with contextlib.suppress(ValueError):
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                mapping = parsed
    answers: dict[str, str] = {}
    for q in questions:
        text = str(q.get("question") or "")
        if mapping:
            for key in (text, q.get("header"), q.get("id")):
                if key and key in mapping:
                    value = mapping[key]
                    answers[text] = ", ".join(value) if isinstance(value, list) else str(value)
                    break
        else:
            answers[text] = answer
    return answers


def _questions(arg: Mapping[str, Any]) -> tuple[AskQuestion, ...]:
    out: list[AskQuestion] = []
    for q in arg.get("questions") or []:
        if not isinstance(q, dict):
            continue
        options = tuple(
            AskOption(str(o.get("label") or ""), str(o.get("description") or ""))
            for o in q.get("options") or []
            if isinstance(o, dict)
        )
        out.append(
            AskQuestion(
                question=str(q.get("question") or ""),
                options=options,
                multi_select=bool(q.get("multiSelect")),
                header=str(q.get("header") or ""),
                id=str(q.get("id") or ""),
            )
        )
    return tuple(out)


def _without_flag(args: Sequence[str], flag: str) -> list[str]:
    """``args`` without ``flag`` and its value (runs started before the
    effort had its own field carry it here)."""
    out = list(args)
    while flag in out:
        index = out.index(flag)
        del out[index : index + 2]
    return out


def _permission_title(tool: str, request: Mapping[str, Any]) -> str:
    if tool == "ExitPlanMode":
        return "Approve the plan"
    if request.get("title"):
        return str(request["title"])
    name = str(request.get("display_name") or tool)
    description = str(request.get("description") or "")
    return f"Allow {name}: {description}" if description else f"Allow {name}"


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [str(c.get("text") or "") for c in content if isinstance(c, dict)]
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


def _iso_time(value: Any) -> str:
    if isinstance(value, int | float) and value > 0:
        seconds = value / 1000 if value > 10**11 else value
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    return str(value) if isinstance(value, str) else ""
