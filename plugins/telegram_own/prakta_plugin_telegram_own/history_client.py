"""prakta-telegram-history: read and search the owner's Telegram chats.

Asks the running ``telegram_own`` channel over its Unix socket. Standard
library only: the skill runs this same file with any ``python3``.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def default_socket() -> Path:
    root = os.environ.get("PRAKTA_DATA_DIR") or "~/.prakta/data"
    return Path(root).expanduser() / "plugin-data" / "telegram_own" / "history.sock"


def ask(path: Path, request: dict[str, Any], *, timeout: float = 60.0) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(str(path))
        conn.sendall(json.dumps(request).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data)


def _when(at: str) -> str:
    try:
        return datetime.fromisoformat(at).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return at


def render(response: dict[str, Any]) -> str:
    if "chats" in response:
        return "\n".join(f"{c['id']}\t{c['kind']}\t{c['title']}" for c in response["chats"])
    chat = response["chat"]
    lines = [f"# {chat['title']} ({chat['id']})"]
    for m in response["messages"]:
        who = "me" if m["out"] else m["sender"] or m["sender_id"]
        ref = f"#{m['id']}" + (f", reply to #{m['reply_to']}" if m["reply_to"] else "")
        lines.append(f"[{_when(m['at'])}] {who} ({ref}): {m['text']}")
    if not response["messages"]:
        lines.append("(no messages)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prakta-telegram-history",
        description="Read earlier messages of a Telegram chat, or search it, "
        "through the owner's account (the running telegram_own channel).",
    )
    parser.add_argument("chat", nargs="?", help="chat id, @username, t.me link or title")
    parser.add_argument("--limit", type=int, default=50, help="messages to return (max 500)")
    parser.add_argument("--search", help="only messages containing this text")
    parser.add_argument("--before", type=int, help="only messages older than this message id")
    parser.add_argument("--chats", action="store_true", help="list recent chats instead")
    parser.add_argument("--json", action="store_true", help="print the raw JSON response")
    parser.add_argument("--socket", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.chats and not args.chat:
        parser.error("name a chat, or pass --chats to list them")
    request: dict[str, Any] = (
        {"op": "chats", "limit": args.limit}
        if args.chats
        else {"chat": args.chat, "limit": args.limit, "search": args.search, "before": args.before}
    )
    path = args.socket or default_socket()
    try:
        response = ask(path, request)
    except OSError as e:
        print(
            f"prakta-telegram-history: cannot reach the telegram_own channel at {path} ({e}); "
            "is the plugin enabled and logged in?",
            file=sys.stderr,
        )
        return 2
    if not response.get("ok"):
        print(f"prakta-telegram-history: {response.get('error')}", file=sys.stderr)
        return 1
    print(json.dumps(response, ensure_ascii=False, indent=1) if args.json else render(response))
    return 0


if __name__ == "__main__":
    sys.exit(main())
