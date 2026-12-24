"""A JSON-RPC client for ``codex app-server`` mapped onto the six events.

Protocol facts (codex-cli 0.167): one JSON object per line; server
messages omit ``"jsonrpc"``; server-initiated requests (approvals,
``item/tool/requestUserInput``) carry an ``id`` and need a ``result``.
``turn/steer`` adds input to the running turn. On interrupt the in-flight
tool item never gets ``item/completed``, so open items are closed here when
the turn completes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from prakta_sdk import (
    Asked,
    AskOption,
    AskQuestion,
    BufferedRun,
    Ended,
    Machine,
    Process,
    QuotaReset,
    Said,
    Thought,
    Tool,
    Usage,
)
from prakta_sdk.events import EndedFailure, WorkerEvent

log = logging.getLogger("prakta.plugins.codex")

DENY_WORDS = frozenset({"deny", "denied", "no", "reject", "decline", "cancel"})
CLIENT_INFO = {"name": "prakta", "title": "Prakta", "version": "1"}


@dataclass(frozen=True, slots=True)
class CodexSpec:
    """How to launch ``codex app-server`` and the thread it runs."""

    argv: Sequence[str]
    cwd: str
    env: Mapping[str, str] = field(default_factory=dict)
    model: str = ""
    effort: str = ""
    sandbox: str = "workspace-write"
    approval_policy: str = "on-request"
    #: Folders of skills codex reads beside the ones in its home.
    skill_roots: Sequence[str] = ()
    #: Prakta's CODEX_HOME for it; empty when it runs in the owner's.
    home: str = ""


class CodexClient(BufferedRun):
    """One codex thread (:attr:`session_id` is the thread id).

    The app-server runs while there is work: when a turn completes and no
    input is pending stdin is closed, the server exits and :class:`Ended` is
    emitted; :meth:`say` afterwards relaunches it and resumes the thread.
    """

    def __init__(self, machine: Machine, *, stop_wait: float = 3.0) -> None:
        super().__init__()
        self.machine = machine
        self._stop_wait = stop_wait
        self._spec: CodexSpec | None = None
        self._process: Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._asks: dict[str, dict[str, Any]] = {}
        self._stopping = False
        self.exit_code: int | None = None
        self._reset_process_state()

    def _reset_process_state(self) -> None:
        self.turn_id = ""
        self._turn_open = False
        self._open_items: dict[str, Tool] = {}
        self._last_text = ""
        self._error: dict[str, Any] = {}
        self._resets_at = ""
        self._ended: Ended | None = None
        self._stdin_closed = False
        self._stderr: deque[str] = deque(maxlen=20)
        self._line = 0
        self._line_seq = 0

    @property
    def process_id(self) -> str:
        return self._process.id if self._process is not None else ""

    # -- lifecycle --------------------------------------------------------

    async def start(self, spec: CodexSpec, prompt: str, *, thread_id: str = "") -> str:
        """Launch the server, start (or resume) the thread and the first turn."""
        self._spec = spec
        async with self._lock:
            await self._launch(prompt, resume=thread_id)
        await self._maybe_idle()
        return self.session_id

    async def _launch(self, prompt: str, *, resume: str = "") -> None:
        assert self._spec is not None
        spec = self._spec
        self._reset_process_state()
        self._stopping = False
        self.exit_code = None
        self.reopen()
        self._process = await self.machine.spawn(spec.argv, cwd=spec.cwd, env=dict(spec.env))
        self._reader = asyncio.create_task(self._read(self._process, 0))
        await self._request(
            "initialize",
            {"clientInfo": CLIENT_INFO, "capabilities": {"experimentalApi": True}},
        )
        await self._notify("initialized", {})
        if spec.skill_roots:
            # A codex without this request runs without the skills.
            with contextlib.suppress(RuntimeError):
                roots = {"extraRoots": list(spec.skill_roots)}
                await self._request("skills/extraRoots/set", roots)
        thread = {
            "cwd": spec.cwd,
            "approvalPolicy": spec.approval_policy,
            "sandbox": spec.sandbox,
            **({"model": spec.model} if spec.model else {}),
        }
        if resume:
            result = await self._request("thread/resume", {"threadId": resume, **thread})
        else:
            result = await self._request("thread/start", thread)
        self.session_id = str((result.get("thread") or {}).get("id") or resume)
        if prompt:
            await self._start_turn(prompt)

    async def _start_turn(self, text: str) -> None:
        assert self._spec is not None
        params: dict[str, Any] = {"threadId": self.session_id, "input": _input(text)}
        if self._spec.model:
            params["model"] = self._spec.model
        if self._spec.effort:
            params["effort"] = self._spec.effort
        self._turn_open = True
        self._ended = None
        result = await self._request("turn/start", params)
        self.turn_id = str((result.get("turn") or {}).get("id") or self.turn_id)

    async def attach(self, spec: CodexSpec, state: Mapping[str, Any], after_line: int = 0) -> None:
        """Resume after a server restart from :meth:`state`."""
        self._spec = spec
        self.session_id = str(state.get("session_id") or "")
        self._next_id = int(state.get("next_id") or 1) + 1000  # never reuse an in-flight id
        process_id = str(state.get("process_id") or "")
        if not process_id or state.get("idle"):
            self.finish()
            return
        self._asks = {str(k): dict(v) for k, v in (state.get("asks") or {}).items()}
        self.turn_id = str(state.get("turn_id") or "")
        self._turn_open = bool(state.get("turn_open"))
        self._stdin_closed = bool(state.get("stdin_closed"))
        self._process = await self.machine.reattach(process_id)
        self._reader = asyncio.create_task(self._read(self._process, after_line))

    def state(self) -> dict[str, Any]:
        spec = self._spec
        launch = (
            {
                "cwd": spec.cwd,
                "model": spec.model,
                "effort": spec.effort,
                "sandbox": spec.sandbox,
                "approval_policy": spec.approval_policy,
                "home": spec.home,
            }
            if spec is not None
            else {}
        )
        return {
            "session_id": self.session_id,
            "process_id": self.process_id,
            "turn_id": self.turn_id,
            "turn_open": self._turn_open,
            "asks": self._asks,
            "next_id": self._next_id,
            "stdin_closed": self._stdin_closed,
            "idle": self.finished,
            "launch": launch,
        }

    # -- host -> server ---------------------------------------------------

    async def _send(self, message: dict[str, Any]) -> None:
        if self._process is None or self._stdin_closed:
            raise RuntimeError("the codex app-server's input is closed")
        await self._process.write(json.dumps(message, ensure_ascii=False) + "\n")

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        await self._send({"id": request_id, "method": method, "params": params})
        reader = self._reader
        waiters: list[asyncio.Future[Any]] = [future]
        if reader is not None:
            waiters.append(reader)  # type: ignore[arg-type]
        await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        if not future.done():
            raise RuntimeError(f"codex app-server exited before answering {method}")
        return future.result()

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._send({"method": method, "params": params})

    async def say(self, text: str) -> None:
        """Steer the running turn, start the next one, or resume the thread."""
        async with self._lock:
            if self._process is None or self._stdin_closed:
                if self._reader is not None:
                    await asyncio.shield(self._reader)
                if self._spec is None:
                    raise RuntimeError("this run was never started")
                await self._launch(text, resume=self.session_id)
            elif not (self._turn_open and self.turn_id and await self._steer(text)):
                await self._start_turn(text)
        await self._maybe_idle()

    async def configure(self, *, model: str, effort: str) -> None:
        if self._spec is None:
            raise RuntimeError("this run was never started")
        self._spec = replace(self._spec, model=model or self._spec.model, effort=effort)

    async def _steer(self, text: str) -> bool:
        """Add ``text`` to the running turn; False when it ended meanwhile."""
        try:
            await self._request(
                "turn/steer",
                {
                    "threadId": self.session_id,
                    "expectedTurnId": self.turn_id,
                    "input": _input(text),
                },
            )
        except RuntimeError:
            return False
        return True

    async def answer(self, ask_id: str, answer: str) -> None:
        ask = self._asks.pop(ask_id, None)
        if ask is None:
            raise KeyError(f"no open ask {ask_id!r}")
        if ask["method"] == "item/tool/requestUserInput":
            result: dict[str, Any] = {"answers": _user_input_answers(ask["questions"], answer)}
        else:
            denied = answer.strip().lower() in DENY_WORDS
            result = {"decision": "decline" if denied else "accept"}
        await self._send({"id": ask["id"], "result": result})

    async def interrupt(self) -> None:
        if self._turn_open and self.turn_id:
            await self._send(
                {
                    "id": self._take_id(),
                    "method": "turn/interrupt",
                    "params": {"threadId": self.session_id, "turnId": self.turn_id},
                }
            )

    def _take_id(self) -> int:
        request_id = self._next_id
        self._next_id += 1
        return request_id

    async def stop(self, grace: float = 10.0) -> None:
        process, reader = self._process, self._reader
        if process is None or reader is None or reader.done():
            return
        self._stopping = True
        async with self._lock:
            if not self._stdin_closed:
                with contextlib.suppress(Exception):
                    await self.interrupt()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._turn_closed(), self._stop_wait)
                self._stdin_closed = True
                with contextlib.suppress(Exception):
                    await process.close_stdin()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(reader), self._stop_wait)
        await process.stop(grace)
        await reader

    async def _turn_closed(self) -> None:
        while self._turn_open and self._reader is not None and not self._reader.done():
            await asyncio.sleep(0.05)

    async def wait(self) -> int:
        if self._reader is not None:
            await asyncio.shield(self._reader)
        return self.exit_code if self.exit_code is not None else 0

    # -- server -> host ---------------------------------------------------

    def _emit(self, event: WorkerEvent) -> None:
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
            log.exception("codex: reading %s failed", process.id)
            self._stderr.append(f"{type(exc).__name__}: {exc}")
        await self._exited(code)

    async def _handle(self, msg: dict[str, Any]) -> None:
        method = msg.get("method")
        if method is None:
            future = self._pending.pop(int(msg.get("id") or -1), None)
            if future is not None and not future.done():
                if "error" in msg:
                    future.set_exception(RuntimeError(json.dumps(msg["error"])))
                else:
                    future.set_result(msg.get("result") or {})
            return
        params = msg.get("params") or {}
        if "id" in msg:
            await self._server_request(msg["id"], str(method), params)
            return
        if method == "turn/started":
            self.turn_id = str((params.get("turn") or {}).get("id") or self.turn_id)
            self._turn_open = True
        elif method == "item/started":
            self._item_started(params.get("item") or {})
        elif method == "item/completed":
            self._item_completed(params.get("item") or {})
        elif method == "item/agentMessage/delta" and params.get("delta"):
            self._emit(Said(str(params["delta"]), partial=True))
        elif method == "item/reasoning/summaryTextDelta" and params.get("delta"):
            self._emit(Thought(str(params["delta"]), partial=True))
        elif method == "thread/tokenUsage/updated":
            self._usage(params)
        elif method == "error":
            self._error = params.get("error") or {}
        elif method == "account/rateLimits/updated":
            self._rate_limits(params.get("rateLimits") or {})
        elif method == "serverRequest/resolved":
            request_id = str(params.get("requestId"))
            self._asks.pop(request_id, None)
        elif method == "turn/completed":
            await self._turn_completed(params.get("turn") or {})

    def _item_started(self, item: dict[str, Any]) -> None:
        tool = _tool_start(item)
        if tool is not None:
            self._open_items[tool.call_id] = tool
            self._emit(tool)

    def _item_completed(self, item: dict[str, Any]) -> None:
        kind = item.get("type")
        if kind == "agentMessage":
            text = str(item.get("text") or "")
            if text:
                self._last_text = text
                self._emit(Said(text))
        elif kind == "reasoning":
            summary = "\n".join(str(s) for s in item.get("summary") or [] if s)
            if summary:
                self._emit(Thought(summary))
        elif kind == "userMessage":
            return
        else:
            started = self._open_items.pop(str(item.get("id") or ""), None)
            end = _tool_end(item, started)
            if end is not None:
                self._emit(end)

    def _usage(self, params: dict[str, Any]) -> None:
        last = (params.get("tokenUsage") or {}).get("last") or {}
        cached = int(last.get("cachedInputTokens") or 0)
        written = int(last.get("cacheWriteInputTokens") or 0)
        total_in = int(last.get("inputTokens") or 0)
        event = Usage(
            input_tokens=max(total_in - cached - written, 0),
            output_tokens=int(last.get("outputTokens") or 0),
            cache_read_tokens=cached,
            cache_write_tokens=written,
            model=self._spec.model if self._spec else "",
        )
        if total_in or event.output_tokens:
            self._emit(event)

    def _rate_limits(self, limits: dict[str, Any]) -> None:
        for window in ("primary", "secondary"):
            resets = (limits.get(window) or {}).get("resetsAt")
            if resets:
                self._resets_at = str(resets)

    async def _server_request(self, request_id: Any, method: str, params: dict[str, Any]) -> None:
        ask_id = str(request_id)
        if method == "item/tool/requestUserInput":
            questions = _questions(params.get("questions") or [])
            self._asks[ask_id] = {
                "id": request_id,
                "method": method,
                "questions": params.get("questions") or [],
            }
            self._emit(
                Asked(
                    ask_id=ask_id,
                    kind="question",
                    questions=questions,
                    title=questions[0].question if questions else "Question",
                    tool_name="request_user_input",
                )
            )
        elif method == "item/commandExecution/requestApproval":
            self._asks[ask_id] = {"id": request_id, "method": method}
            command = str(params.get("command") or "")
            self._emit(
                Asked(
                    ask_id=ask_id,
                    kind="permission",
                    title=f"Run: {command}",
                    tool_name="Bash",
                    arg={
                        "command": command,
                        "cwd": params.get("cwd"),
                        "reason": params.get("reason"),
                    },
                )
            )
        elif method == "item/fileChange/requestApproval":
            self._asks[ask_id] = {"id": request_id, "method": method}
            started = self._open_items.get(str(params.get("itemId") or ""))
            self._emit(
                Asked(
                    ask_id=ask_id,
                    kind="permission",
                    title="Apply file changes",
                    tool_name="Edit",
                    arg={**(started.arg if started else {}), "reason": params.get("reason")},
                )
            )
        else:
            with contextlib.suppress(RuntimeError):
                await self._send(
                    {
                        "id": request_id,
                        "error": {"code": -32601, "message": f"unsupported request {method}"},
                    }
                )

    async def _turn_completed(self, turn: dict[str, Any]) -> None:
        status = str(turn.get("status") or "")
        for call_id, started in list(self._open_items.items()):
            self._emit(Tool("end", started.name, started.arg, "interrupted", True, call_id=call_id))
        self._open_items.clear()
        self._turn_open = False
        self._asks.clear()
        if status == "completed":
            self._ended = Ended(final_text=_final_text(turn) or self._last_text)
        elif status == "interrupted":
            self._ended = Ended(failure="interrupted", message="interrupted")
        else:
            error = turn.get("error") or self._error
            failure, message = _classify(error)
            quota = QuotaReset(self._resets_at) if failure == "quota" else None
            self._ended = Ended(failure=failure, message=message, quota=quota)
        self._last_text = ""
        await self._maybe_idle()

    async def _maybe_idle(self) -> None:
        """Close stdin (ending the server) once a turn completed with no
        input pending. A held lock means input is being sent or the run is
        stopping; the holder calls this again when done."""
        if (
            self._stdin_closed
            or self._process is None
            or self._turn_open
            or self._ended is None
            or self._lock.locked()
        ):
            return
        self._stdin_closed = True
        await self._process.close_stdin()

    async def _exited(self, code: int) -> None:
        self.exit_code = code
        for future in self._pending.values():
            if not future.done():
                future.set_exception(RuntimeError("codex app-server exited"))
        self._pending.clear()
        self._asks.clear()
        ended = self._ended
        if ended is None:
            detail = "\n".join(self._stderr).strip()
            failure: EndedFailure = "interrupted" if self._stopping else "error"
            ended = Ended(failure=failure, message=detail or f"exited with code {code}")
        self._emit(replace(ended, exit_code=code))
        self.finish()


def _input(text: str) -> list[dict[str, Any]]:
    return [{"type": "text", "text": text, "text_elements": []}]


def _final_text(turn: dict[str, Any]) -> str:
    texts = [
        str(item.get("text") or "")
        for item in turn.get("items") or []
        if isinstance(item, dict) and item.get("type") == "agentMessage"
    ]
    return texts[-1] if texts else ""


def _tool_start(item: dict[str, Any]) -> Tool | None:
    kind = item.get("type")
    call_id = str(item.get("id") or "")
    if kind == "commandExecution":
        return Tool(
            "start",
            "Bash",
            {"command": item.get("command"), "cwd": item.get("cwd")},
            call_id=call_id,
        )
    if kind == "fileChange":
        changes = item.get("changes") or []
        paths = [str(c.get("path") or "") for c in changes if isinstance(c, dict)]
        return Tool("start", "Edit", {"paths": paths, "changes": changes}, call_id=call_id)
    if kind == "mcpToolCall":
        name = f"{item.get('server')}/{item.get('tool')}"
        arg = item.get("arguments")
        return Tool("start", name, arg if isinstance(arg, dict) else {}, call_id=call_id)
    if kind == "webSearch":
        return Tool("start", "WebSearch", {"query": item.get("query")}, call_id=call_id)
    if kind == "dynamicToolCall":
        arg = item.get("arguments")
        name = str(item.get("tool") or "tool")
        return Tool("start", name, arg if isinstance(arg, dict) else {}, call_id=call_id)
    return None


def _tool_end(item: dict[str, Any], started: Tool | None) -> Tool | None:
    if started is None:
        started = _tool_start(item)
        if started is None:
            return None
    status = str(item.get("status") or "")
    failed = status in ("failed", "declined")
    if item.get("type") == "commandExecution":
        result = str(item.get("aggregatedOutput") or "")
        failed = failed or item.get("exitCode") not in (0, None)
    elif item.get("type") == "fileChange":
        result = "\n".join(str(c.get("diff") or "") for c in item.get("changes") or [])
    else:
        result = json.dumps(item.get("result") or item.get("error") or status)
    return Tool("end", started.name, started.arg, result, failed, call_id=started.call_id)


def _questions(raw: Sequence[Any]) -> tuple[AskQuestion, ...]:
    out = []
    for q in raw:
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
                header=str(q.get("header") or ""),
                id=str(q.get("id") or ""),
            )
        )
    return tuple(out)


def _user_input_answers(questions: Sequence[Any], answer: str) -> dict[str, Any]:
    mapping: dict[str, Any] = {}
    if answer.strip().startswith("{"):
        with contextlib.suppress(ValueError):
            parsed = json.loads(answer)
            if isinstance(parsed, dict):
                mapping = parsed
    answers: dict[str, Any] = {}
    for q in questions:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or "")
        value: Any = answer
        if mapping:
            value = next(
                (mapping[k] for k in (qid, q.get("question"), q.get("header")) if k in mapping),
                "",
            )
        answers[qid] = {"answers": value if isinstance(value, list) else [str(value)]}
    return answers


def _classify(error: Any) -> tuple[EndedFailure, str]:
    if not isinstance(error, dict):
        return "error", str(error or "turn failed")
    message = str(error.get("message") or "turn failed")
    info = error.get("codexErrorInfo")
    names = set()
    status = None
    if isinstance(info, str):
        names.add(info)
    elif isinstance(info, dict):
        for key, value in info.items():
            names.add(key)
            if isinstance(value, dict) and value.get("httpStatusCode"):
                status = int(value["httpStatusCode"])
    if "unauthorized" in names or status == 401:
        return "auth_expired", message
    if names & {"usageLimitExceeded", "rateLimitExceeded"} or status == 429:
        return "quota", message
    return "error", message
