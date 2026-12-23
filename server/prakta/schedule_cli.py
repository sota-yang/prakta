"""``prakta schedule`` verbs: list/create/update/delete scheduled jobs and
event rules.

Thin wrappers over ``/api/schedules`` with the owner token. A schedule either
sends a message to an agent (``--agent`` + ``--message``) or runs a plugin job
(``--plugin`` + ``--job``), on a five-field ``--cron`` or a natural ``--when``
("每天 9:00"). With ``--event`` it instead opens a task with the message each time
a plugin reports that event; ``prakta schedule events`` lists them.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .conversation_cli import Client, CliError

SESSION_HELP = (
    "conversation id that receives each run (e.g. dm-review); "
    "without it a schedule runs in its own conversation"
)


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    schedule = commands.add_parser("schedule", help="list/create/update/delete schedules")
    sub = schedule.add_subparsers(dest="schedule_command", required=True)

    lst = sub.add_parser("list", help="list schedules")
    lst.add_argument("--agent", help="filter by agent id")
    lst.add_argument("--json", action="store_true")

    create = sub.add_parser("create", help="create a schedule")
    create.add_argument("--agent", required=True, help="agent id that receives the run")
    create.add_argument("--title")
    create.add_argument("--message", help="message to send the agent")
    create.add_argument("--plugin", help="plugin id for a job schedule")
    create.add_argument("--job", help="plugin job name (with --plugin)")
    when = create.add_mutually_exclusive_group(required=True)
    when.add_argument("--cron", help="five-field cron expression")
    when.add_argument("--when", help='natural schedule, e.g. "每天 9:00"')
    when.add_argument("--event", help="fire on a plugin's event, as `<plugin>.<event>`")
    create.add_argument("--timezone")
    create.add_argument("--session", help=SESSION_HELP)
    create.add_argument("--disable", action="store_true", help="create disabled")
    create.add_argument("--json", action="store_true")

    update = sub.add_parser("update", help="update a schedule")
    update.add_argument("schedule_id")
    update.add_argument("--title")
    update.add_argument("--message")
    when = update.add_mutually_exclusive_group()
    when.add_argument("--cron")
    when.add_argument("--when")
    update.add_argument("--timezone")
    update.add_argument("--session", help=SESSION_HELP + '; "" clears it')
    state = update.add_mutually_exclusive_group()
    state.add_argument("--enable", action="store_true")
    state.add_argument("--disable", action="store_true")
    update.add_argument("--json", action="store_true")

    events = sub.add_parser("events", help="list what the plugins can report")
    events.add_argument("--json", action="store_true")

    delete = sub.add_parser("delete", help="delete a schedule")
    delete.add_argument("schedule_id")
    delete.add_argument("--json", action="store_true")


def run(args: argparse.Namespace) -> None:
    try:
        client = Client.from_env()
        if args.schedule_command == "list":
            _list(client, args)
        elif args.schedule_command == "create":
            _create(client, args)
        elif args.schedule_command == "update":
            _update(client, args)
        elif args.schedule_command == "delete":
            _delete(client, args)
        elif args.schedule_command == "events":
            _events(client, args)
        else:  # pragma: no cover
            raise CliError("unknown schedule command")
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _list(client: Client, args: argparse.Namespace) -> None:
    params = {"agent_id": args.agent} if getattr(args, "agent", None) else {}
    items = client.get("/api/schedules", **params)["items"]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for s in items:
        state = "on" if s.get("enabled") else "off"
        when = s.get("when") or s.get("cron") or ""
        label = s.get("title") or s.get("message") or s.get("job") or ""
        target = f"  → {s['session_id']}" if s.get("session_id") else ""
        print(f"{s['id']}  [{state}]  {when:<16} {label}{target}")


def _events(client: Client, args: argparse.Namespace) -> None:
    items = client.get("/api/events")["items"]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for e in items:
        print(f"{e['id']}  {e['plugin_name']}: {e['title']}")


def _when_fields(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "cron", None):
        return {"cron": args.cron}
    if getattr(args, "when", None):
        return {"when": args.when}
    if getattr(args, "event", None):
        return {"event": args.event}
    return {}


def _create(client: Client, args: argparse.Namespace) -> None:
    if bool(args.plugin) != bool(args.job):
        raise CliError("--plugin and --job must be given together")
    if not args.message and not (args.plugin and args.job):
        raise CliError("give --message or both --plugin and --job")
    body: dict[str, Any] = {"agent_id": args.agent, "enabled": not args.disable}
    body.update(_when_fields(args))
    for key in ("title", "message", "timezone"):
        value = getattr(args, key, None)
        if value:
            body[key] = value
    session = (getattr(args, "session", None) or "").strip()
    if session:
        body["session_id"] = session
    if args.plugin:
        body["plugin_id"] = args.plugin
        body["job"] = args.job
    view = client.post("/api/schedules", body)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
    else:
        print(f"created schedule {view.get('id')}")


def _update(client: Client, args: argparse.Namespace) -> None:
    body: dict[str, Any] = {}
    body.update(_when_fields(args))
    for key in ("title", "message", "timezone"):
        value = getattr(args, key, None)
        if value is not None:
            body[key] = value
    session = getattr(args, "session", None)
    if session is not None:
        body["session_id"] = session.strip()
    if args.enable:
        body["enabled"] = True
    if args.disable:
        body["enabled"] = False
    view = client.patch(f"/api/schedules/{args.schedule_id}", body)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
    else:
        print(f"updated schedule {args.schedule_id}")


def _delete(client: Client, args: argparse.Namespace) -> None:
    client.delete(f"/api/schedules/{args.schedule_id}")
    if getattr(args, "json", False):
        print("null")
    else:
        print(f"deleted schedule {args.schedule_id}")
