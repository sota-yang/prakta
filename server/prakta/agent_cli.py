"""``prakta agent|ask|binding`` verbs: Bots, open asks and channel bindings.

Thin wrappers over ``/api/agents``, ``/api/asks`` and ``/api/bindings`` with
the owner token, the same reach as the web shell. ``ask answer`` posts to the
answer route the web uses, so a Bot's ask and a worker's resolve alike.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .conversation_cli import Client, CliError

COMMANDS = ("agent", "ask", "binding")
WAKES = ("mention", "every_message")


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    agent = commands.add_parser("agent", help="list/show/create/update Bots (agents)")
    agent_sub = agent.add_subparsers(dest="agent_command", required=True)
    al = agent_sub.add_parser("list", help="list Bots")
    al.add_argument("--json", action="store_true")
    ash = agent_sub.add_parser("show", help="print a Bot's SOUL.md")
    ash.add_argument("agent_id")
    ash.add_argument("--json", action="store_true")

    ac = agent_sub.add_parser("create", help="create a Bot")
    ac.add_argument("--id", required=True, help="lowercase letters, digits, - and _")
    ac.add_argument("--name", required=True, help="display name")
    _profile_flags(ac)
    _persona_flags(ac)
    ac.add_argument("--json", action="store_true")

    au = agent_sub.add_parser("update", help="change what a Bot is and works with")
    au.add_argument("agent_id")
    au.add_argument("--name")
    _profile_flags(au)
    _persona_flags(au)
    au.add_argument("--json", action="store_true")

    ask = commands.add_parser("ask", help="list/answer open asks from Bots and workers")
    ask_sub = ask.add_subparsers(dest="ask_command", required=True)
    kl = ask_sub.add_parser("list", help="list open asks")
    kl.add_argument("--session", help="only the asks shown in this conversation/session")
    kl.add_argument("--json", action="store_true")
    ka = ask_sub.add_parser("answer", help="answer one open ask")
    ka.add_argument("ask_id")
    answer = ka.add_mutually_exclusive_group(required=True)
    answer.add_argument("--text", help="answer text (or the option label)")
    answer.add_argument(
        "--option-index", type=int, help="zero-based numeric option index (0 is the first)"
    )
    ka.add_argument("--json", action="store_true")

    binding = commands.add_parser("binding", help="list chats and route a chat to a Bot")
    binding_sub = binding.add_subparsers(dest="binding_command", required=True)
    bl = binding_sub.add_parser("list", help="list bound chats and their Bots")
    bl.add_argument("--channel")
    bl.add_argument("--agent", help="only chats routed to this Bot")
    bl.add_argument("--unbound", action="store_true", help="list chats nobody is bound to")
    bl.add_argument("--json", action="store_true")
    bs = binding_sub.add_parser("set", help="route a chat to a Bot (bind it when unbound)")
    target = bs.add_mutually_exclusive_group(required=True)
    target.add_argument("--binding", help="binding id (prakta binding list)")
    target.add_argument("--chat", help="platform chat id (with --channel)")
    bs.add_argument("--channel", help="channel of --chat (tg, fs, ...)")
    bs.add_argument("--agent", required=True, help="Bot id that answers the chat")
    bs.add_argument("--wake", choices=WAKES, help="group chats: wake on @ or on every message")
    bs.add_argument("--json", action="store_true")


def _profile_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--description", help="one line saying what it is for")
    parser.add_argument("--model", help="model id; empty uses the default model")
    parser.add_argument("--effort", help="low, medium, high, xhigh or max; empty uses the default")
    parser.add_argument("--color", help="olive, teal, cyan, blue, indigo, violet, magenta, pink")


def _persona_flags(parser: argparse.ArgumentParser) -> None:
    persona = parser.add_mutually_exclusive_group()
    persona.add_argument("--persona", help="SOUL.md body (who it is, how it works)")
    persona.add_argument("--persona-file", dest="persona_file", help="read the SOUL.md body here")


def _persona(args: argparse.Namespace) -> str | None:
    if args.persona_file:
        try:
            return Path(args.persona_file).expanduser().read_text("utf-8")
        except OSError as exc:
            raise CliError(f"--persona-file: {exc}") from None
    return args.persona


def run(args: argparse.Namespace) -> None:
    try:
        client = Client.from_env()
        if args.command == "agent":
            _run_agent(client, args)
        elif args.command == "ask":
            _run_ask(client, args)
        else:
            _run_binding(client, args)
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _emit(value: Any, as_json: bool, line: str) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2) if as_json else line)


# ---------------------------------------------------------------- agent


def _run_agent(client: Client, args: argparse.Namespace) -> None:
    if args.agent_command == "list":
        items = client.get("/api/agents")["items"]
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return
        for a in items:
            extra = f"  {a['description']}" if a.get("description") else ""
            print(f"{a['id']}  {a['name']}  ({a.get('model') or '-'}){extra}")
    elif args.agent_command == "show":
        view = client.get(f"/api/agents/{args.agent_id}")
        soul = view.get("soul") or {}
        _emit(view, args.json, soul.get("content") or soul.get("body_md") or "")
    elif args.agent_command == "create":
        body: dict[str, Any] = {"id": args.id, "name": args.name}
        body.update(_profile_body(args))
        persona = _persona(args)
        if persona:
            body["persona"] = persona
        view = client.post("/api/agents", body)
        _emit(
            view,
            args.json,
            f"created Bot {view['id']} ({view['name']}), DM {view['dm_session_id']}",
        )
    else:
        body = _profile_body(args)
        if args.name is not None:
            body["name"] = args.name
        persona = _persona(args)
        if persona is not None:
            if not persona.strip():
                raise CliError("--persona is empty")
            body["persona"] = persona
        if not body:
            raise CliError("give --name, --description, --model, --effort, --color or --persona")
        view = client.patch(f"/api/agents/{args.agent_id}", body)
        _emit(view, args.json, f"updated Bot {view['id']}")


def _profile_body(args: argparse.Namespace) -> dict[str, Any]:
    return {
        key: getattr(args, key)
        for key in ("description", "model", "effort", "color")
        if getattr(args, key) is not None
    }


# ---------------------------------------------------------------- ask


def _run_ask(client: Client, args: argparse.Namespace) -> None:
    if args.ask_command == "list":
        params = {"state": "open", "session_id": args.session}
        items = client.get("/api/asks", **params)["items"]
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return
        if not items:
            print("no open asks")
        for ask in items:
            print(f"{ask['id']}  [{ask.get('source', '')}] {ask.get('session_id', '')}")
            print(f"  {ask.get('title') or ask.get('question') or ''}".rstrip())
            if ask.get("title") and ask.get("question"):
                print(f"  问题: {ask['question']}")
            for index, option in enumerate(ask.get("options") or []):
                print(f"  {index}. {option.get('label', '')}")
        return
    if args.option_index is None and not (args.text or "").strip():
        raise CliError("give --text or --option-index")
    body: dict[str, Any] = {}
    if args.text is not None:
        body["text"] = args.text
    if args.option_index is not None:
        body["option_index"] = args.option_index
    result = client.post(f"/api/asks/{args.ask_id}/answer", body)
    _emit(result, args.json, f"answered {args.ask_id}")


# ---------------------------------------------------------------- binding


def _run_binding(client: Client, args: argparse.Namespace) -> None:
    if args.binding_command == "list":
        if args.unbound:
            items = client.get("/api/bindings/unbound")["items"]
            if args.channel:
                items = [c for c in items if c["channel"] == args.channel]
            if args.json:
                print(json.dumps(items, ensure_ascii=False, indent=2))
                return
            for c in items:
                print(f"{c['channel']}  {c['chat_id']}  {c['chat_kind']}  {c['chat_title']}")
            return
        items = client.get("/api/bindings", channel=args.channel, agent_id=args.agent)["items"]
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return
        for b in items:
            state = "" if b.get("enabled", True) else "  (off)"
            wake = f"  wake={b['wake_mode']}" if b.get("wake_mode") else ""
            print(f"{b['id']}  {b['channel']}  {b['match']}  -> {b['agent_id']}{wake}{state}")
        return
    _binding_set(client, args)


def _binding_set(client: Client, args: argparse.Namespace) -> None:
    binding_id = args.binding
    if binding_id is None:
        if not args.channel:
            raise CliError("--chat needs --channel")
        bound = client.get("/api/bindings", channel=args.channel)["items"]
        found = next((b for b in bound if b.get("chat_id") == args.chat), None)
        binding_id = found["id"] if found else None
    if binding_id is not None:
        body: dict[str, Any] = {"agent_id": args.agent}
        if args.wake:
            body["wake_mode"] = args.wake
        view = client.patch(f"/api/bindings/{binding_id}", body)
        _emit(view, args.json, f"{view['match']} -> {view['agent_id']}")
        return
    unbound = client.get("/api/bindings/unbound")["items"]
    chat = next(
        (c for c in unbound if c["channel"] == args.channel and c["chat_id"] == args.chat), None
    )
    title = chat["chat_title"] if chat else ""
    body = {
        "channel": args.channel,
        "chat_id": args.chat,
        "chat_title": title,
        "match": title or args.chat,
        "match_type": "group",
        "agent_id": args.agent,
    }
    if args.wake:
        body["wake_mode"] = args.wake
    view = client.post("/api/bindings", body)
    _emit(view, args.json, f"bound {view['match']} -> {view['agent_id']}")
