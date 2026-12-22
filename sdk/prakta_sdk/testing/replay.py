"""Replay a recorded wire transcript as a fake engine CLI.

Usage: ``python -m prakta_sdk.testing.replay TRANSCRIPT [engine args...]``.

A transcript is JSON lines ``{"t", "dir": "in"|"out", "msg"}``: ``out``
lines are printed to stdout in order; at each ``in`` line the fake reads one
line from stdin and checks it has the recorded ``type`` (and control
``subtype`` / JSON-RPC ``method``), exiting with code 3 on a mismatch. Ids
the host chose are mapped onto the recorded replies: control request ids
(stream-json) and JSON-RPC request ids. A session id passed with
``--session-id``/``--resume`` replaces the recorded one. Stdin reaching EOF
ends the replay, like the real CLIs, with exit code 1 when the last
``result`` printed was an error (Claude Code's behaviour) and 0 otherwise.
A final ``{"dir": "exit", "code": N}`` record forces an exit code; a
``{"dir": "spawn", "argv": [...], "pidfile": ...}`` record starts a child in the
fake's process group (to test that stopping kills the group); a
``{"dir": "sleep", "seconds": N}`` record pauses. With
``--replay-user-messages`` each user message read is echoed back at once
(``isReplay``), as the real CLIs acknowledge stdin messages.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import Any


def _session_override(argv: list[str]) -> str:
    for flag in ("--session-id", "--resume"):
        if flag in argv:
            index = argv.index(flag)
            if index + 1 < len(argv):
                return argv[index + 1]
    return ""


def _key(msg: dict[str, Any]) -> tuple[str, str]:
    if "method" in msg:
        return ("rpc", str(msg["method"]))
    if "id" in msg and ("result" in msg or "error" in msg):
        return ("rpc", "<response>")
    raw = msg.get("request")
    request: dict[str, Any] = raw if isinstance(raw, dict) else {}
    return (str(msg.get("type") or ""), str(request.get("subtype") or ""))


def _rewrite(value: Any, session: str, recorded_session: str) -> Any:
    if not session or not recorded_session:
        return value
    if isinstance(value, dict):
        return {k: _rewrite(v, session, recorded_session) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite(v, session, recorded_session) for v in value]
    if value == recorded_session:
        return session
    return value


def _recorded_session(records: list[dict[str, Any]]) -> str:
    for record in records:
        msg = record.get("msg") or {}
        if record.get("dir") == "out" and msg.get("session_id"):
            return str(msg["session_id"])
    return ""


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: replay TRANSCRIPT [args...]", file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    session = _session_override(argv[1:])
    echo = "--replay-user-messages" in argv[1:]
    recorded_session = _recorded_session(records)
    ids: dict[str, Any] = {}
    last_error = False
    children: list[subprocess.Popen[bytes]] = []
    for record in records:
        direction = record.get("dir")
        if direction == "exit":
            return int(record.get("code") or 0)
        if direction == "sleep":
            time.sleep(float(record.get("seconds") or 0))
            continue
        if direction == "spawn":
            child = subprocess.Popen(
                record["argv"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            children.append(child)
            if record.get("pidfile"):
                with open(record["pidfile"], "w", encoding="utf-8") as handle:
                    handle.write(str(child.pid))
            continue
        msg = record.get("msg") or {}
        if direction == "in":
            line = sys.stdin.readline()
            if not line:
                return 1 if last_error else 0
            got = json.loads(line)
            if _key(got) != _key(msg):
                print(f"replay: expected {_key(msg)}, got {_key(got)}", file=sys.stderr)
                return 3
            if echo and got.get("type") == "user":
                replayed = {**got, "isReplay": True, "session_id": session or recorded_session}
                sys.stdout.write(json.dumps(replayed, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            if "request_id" in msg and "request_id" in got:
                ids[str(msg["request_id"])] = got["request_id"]
            if "id" in msg and "id" in got and "method" in msg:
                ids[json.dumps(msg["id"])] = got["id"]
            continue
        out = _rewrite(msg, session, recorded_session)
        response = out.get("response") if isinstance(out.get("response"), dict) else None
        if response is not None and str(response.get("request_id")) in ids:
            out = {**out, "response": {**response, "request_id": ids[str(response["request_id"])]}}
        if "id" in out and ("result" in out or "error" in out) and json.dumps(out["id"]) in ids:
            out = {**out, "id": ids[json.dumps(out["id"])]}
        if out.get("type") == "result":
            last_error = bool(out.get("is_error"))
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    while sys.stdin.readline():
        pass
    return 1 if last_error else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
