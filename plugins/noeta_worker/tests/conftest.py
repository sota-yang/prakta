"""Fixture: a model source speaking both OpenAI formats on a local port."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

#: Base URL and the turns asked so far, of a source giving one answer.
ChatServer = Callable[[str], AbstractContextManager[tuple[str, list[dict[str, Any]]]]]


@pytest.fixture
def chat_server() -> ChatServer:
    return _chat_server


@contextmanager
def _chat_server(answer: str) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Answers every turn with ``answer``; yields its base URL and the turns
    asked so far, each with the model, the key, the effort and the output limit
    it came with."""
    asked: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._send("application/json", json.dumps({"data": []}))

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(
                {
                    "path": self.path,
                    "key": self.headers.get("Authorization", "").removeprefix("Bearer "),
                    "model": body.get("model"),
                    "effort": body.get("reasoning_effort")
                    or body.get("reasoning", {}).get("effort"),
                    "limits": {k: v for k, v in body.items() if k.startswith("max_")},
                }
            )
            if team := self.headers.get("X-Team"):
                asked[-1]["team"] = team
            if self.path.endswith("/responses"):
                message = {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": answer}],
                }
                done = {
                    "type": "response.completed",
                    "response": {
                        "id": "r-1",
                        "status": "completed",
                        "output": [message],
                        "usage": {"input_tokens": 9, "output_tokens": 1},
                    },
                }
                self._send("text/event-stream", f"data: {json.dumps(done)}\n\n")
                return
            chunk: dict[str, Any] = {"id": "c-1", "object": "chat.completion.chunk"}
            chunks = [
                {**chunk, "choices": [{"index": 0, "delta": {"content": answer}}]},
                {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                {**chunk, "choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 1}},
            ]
            lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
            self._send("text/event-stream", "".join([*lines, "data: [DONE]\n\n"]))

        def _send(self, kind: str, text: str) -> None:
            data = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", asked
    finally:
        server.shutdown()
        server.server_close()
