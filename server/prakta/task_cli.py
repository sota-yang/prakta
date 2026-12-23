"""``prakta task`` verbs: open, list, read and follow up on tasks.

Thin wrappers over ``/api/tasks`` with the owner token. Run in a
conversation's shell, ``start`` says which conversation asks (its id is in the
environment), and the result is reported there.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from prakta.config import CONVERSATION_ENV

from .conversation_cli import Client, CliError

STATES = ("waiting", "running", "done")
LIST_LIMIT = 30


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    task = commands.add_parser("task", help="open/list/show/tell tasks")
    sub = task.add_subparsers(dest="task_command", required=True)

    start = sub.add_parser("start", help="open a task and set a Bot to work on it")
    start.add_argument("--title", help="short name the owner sees; made from the prompt without it")
    start.add_argument("--prompt", required=True, help="everything the work needs to know")
    start.add_argument("--bot", help="Bot id that does it; without it, the one asking")
    start.add_argument("--project", help="project id it is about (prakta project list)")
    start.add_argument(
        "--conversation",
        help=f"conversation that gets the result; without it, {CONVERSATION_ENV}",
    )
    start.add_argument("--json", action="store_true")

    lst = sub.add_parser("list", help="list tasks, the latest changed first")
    lst.add_argument("--state", choices=STATES)
    lst.add_argument("--bot", help="only this Bot's")
    lst.add_argument("--project", help="only about this project")
    lst.add_argument("--query", help="words in the title or what was asked")
    lst.add_argument("--limit", type=int, default=LIST_LIMIT)
    lst.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="what was asked, its Workers and its result")
    show.add_argument("task_id")
    show.add_argument("--json", action="store_true")

    tell = sub.add_parser("tell", help="say something more in a task")
    tell.add_argument("task_id")
    tell.add_argument("--text", required=True)


def run(args: argparse.Namespace) -> None:
    commands = {"start": _start, "list": _list, "show": _show, "tell": _tell}
    try:
        commands[args.task_command](Client.from_env(), args)
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _start(client: Client, args: argparse.Namespace) -> None:
    asked = {
        "prompt": args.prompt,
        "title": args.title,
        "bot_id": args.bot,
        "project_id": args.project,
        "asked_in": args.conversation or os.environ.get(CONVERSATION_ENV),
    }
    task = client.post("/api/tasks", {key: value for key, value in asked.items() if value})
    if args.json:
        _print_json(task)
        return
    print(f"opened {_line(task)}")
    if task.get("asked_in"):
        print("its result is reported here when it is done; no need to wait or to ask for it")


def _list(client: Client, args: argparse.Namespace) -> None:
    page = client.get(
        "/api/tasks",
        state=args.state,
        bot_id=args.bot,
        project_id=args.project,
        q=args.query,
        limit=args.limit,
    )
    if args.json:
        _print_json(page)
        return
    for task in page["items"]:
        print(_line(task))
    if not page["items"]:
        print("no tasks")
    if page.get("next_cursor"):
        print(f"(only the latest {args.limit}; narrow with --query, --state, --bot or --limit)")


def _show(client: Client, args: argparse.Namespace) -> None:
    task = client.get(f"/api/tasks/{args.task_id}")
    if args.json:
        _print_json(task)
        return
    print(_line(task))
    print(f"\nasked:\n{task['goal']}")
    if task["workers"]:
        print("\nWorkers:")
        for worker in task["workers"]:
            print(f"  {worker['id']}  {worker['status']}  {worker['title']}")
    if task.get("result"):
        print(f"\nlast said:\n{task['result']}")


def _tell(client: Client, args: argparse.Namespace) -> None:
    client.post(f"/api/sessions/{args.task_id}/messages", {"text": args.text})
    print(f"sent to {args.task_id}")


def _line(task: dict[str, Any]) -> str:
    return f"{task['id']}  {task['state']}  {task['bot_id']}  {task['title']}"


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))
