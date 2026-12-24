"""``prakta plugin`` verbs, for setting a plugin up and for writing one.

``new``, ``check`` and ``try`` work on a folder without the server; the rest
ask it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any

from prakta import config
from prakta.plugins import (
    PARTS,
    InvalidSettings,
    PluginProblem,
    check_folder,
    new_folder,
    try_part,
)

from .conversation_cli import Client, CliError, read_secrets

MODES = ("allow", "ask", "off")
#: The server gives a plugin's own check a minute.
CHECK_WAIT = 90


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    plugin = commands.add_parser("plugin", help="set up, add and write plugins")
    sub = plugin.add_subparsers(dest="plugin_command", required=True)

    new = sub.add_parser("new", help="make a plugin folder with a small plugin that works")
    new.add_argument("name", help="lower case letters, digits, - and _; it cannot change later")
    new.add_argument("--title", help="the name the owner sees")

    check = sub.add_parser("check", help="read a plugin folder's manifest and load its code")
    check.add_argument("folder", type=Path)

    attempt = sub.add_parser("try", help="run one view, action, opener or model source")
    attempt.add_argument("folder", type=Path)
    attempt.add_argument("part", choices=sorted(PARTS))
    attempt.add_argument("name")
    attempt.add_argument("--input", type=_object, default={}, help="an action's input as JSON")
    attempt.add_argument("--settings", type=_object, default={}, help="settings as JSON")
    attempt.add_argument("--file", type=Path, help="the file for an opener")

    lst = sub.add_parser("list", help="list the plugins Prakta knows")
    lst.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="what a plugin is, its settings and what is missing")
    show.add_argument("name")
    show.add_argument("--json", action="store_true")

    put = sub.add_parser("set", help="save settings, or one secret read from stdin")
    put.add_argument("name")
    put.add_argument("values", nargs="*", metavar="key=value", help="an empty value resets it")
    secret = put.add_mutually_exclusive_group()
    secret.add_argument("--secret", metavar="KEY", help="save what comes on stdin as this secret")
    secret.add_argument("--clear", metavar="KEY", help="remove this secret")

    connect = sub.add_parser("connect", help="check that a plugin works, and turn it on if so")
    connect.add_argument("name")
    disable = sub.add_parser("disable", help="turn a plugin off")
    disable.add_argument("name")

    allow = sub.add_parser("allow", help="what one Bot may use of a plugin")
    allow.add_argument("name")
    allow.add_argument("--bot", required=True, help="Bot id")
    allow.add_argument("--action", action="append", default=[], metavar="name=allow|ask|off")
    allow.add_argument("--off", action="store_true", help="nothing of it")

    execute = sub.add_parser(
        "run", help="run a command with a plugin's secrets in its environment, under their keys"
    )
    execute.add_argument("name")
    execute.add_argument("argv", nargs=argparse.REMAINDER, metavar="-- command …")

    search = sub.add_parser("search", help="list what the plugin sources offer")
    search.add_argument("text", nargs="?", help="only entries with this in them")
    install = sub.add_parser("install", help="install one of them")
    install.add_argument("entry", help="its id (prakta plugin search)")

    reload = sub.add_parser(
        "reload", help="look at a plugin folder again: list a new one, load a changed one"
    )
    reload.add_argument("name")


def _object(text: str) -> dict[str, Any]:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("not a JSON object")
    return value


def run(args: argparse.Namespace) -> None:
    commands = {
        "new": _new,
        "check": _check,
        "try": _try,
        "list": _list,
        "reload": _reload,
        "show": _show,
        "set": _set,
        "connect": _connect,
        "disable": _disable,
        "allow": _allow,
        "run": _run,
        "search": _search,
        "install": _install,
    }
    try:
        commands[args.plugin_command](args)
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _new(args: argparse.Namespace) -> None:
    try:
        folder = new_folder(config.data_dir() / "plugins", args.name, args.title or "")
    except PluginProblem as exc:
        raise CliError(str(exc)) from exc
    print(folder)


def _check(args: argparse.Namespace) -> None:
    problems = check_folder(args.folder)
    if problems:
        raise CliError("this plugin does not load:\n" + "\n".join(f"  {p}" for p in problems))
    print("ok: the manifest is right and its code loads")


def _try(args: argparse.Namespace) -> None:
    try:
        result = asyncio.run(
            try_part(
                args.folder,
                args.part,
                args.name,
                values=args.input,
                settings=args.settings,
                file=args.file,
            )
        )
    except (PluginProblem, InvalidSettings) as exc:
        raise CliError(str(exc)) from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _list(args: argparse.Namespace) -> None:
    items = Client.from_env().get("/api/plugins")["items"]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for item in items:
        print(_line(item))


def _path(name: str, *rest: str) -> str:
    return "/".join(("/api/plugins", urllib.parse.quote(name, safe=""), *rest))


def _show(args: argparse.Namespace) -> None:
    client = Client.from_env()
    item = client.get(_path(args.name))
    settings = client.get(_path(args.name, "settings"))
    if args.json:
        print(json.dumps({"plugin": item, "settings": settings}, ensure_ascii=False, indent=2))
        return
    print(_line(item))
    if item.get("desc"):
        print(item["desc"])
    print(f"folder: {item['path']}")
    guide = (item["manifest"].get("setup") or {}).get("guide")
    if guide:
        print(f"guide: {Path(item['path']) / guide}")
    for problem in item["problems"]:
        print(f"problem: {problem}")
    values, there = settings["values"], set(settings["secrets_configured"])
    for field in settings["fields"]:
        value = values.get(field["key"], field.get("default"))
        choices = "|".join(str(o.get("value", "")) for o in field.get("options") or [])
        kind = f"{field['type']} {choices}".strip()
        told = "" if value in (None, "") else json.dumps(value, ensure_ascii=False)
        print(f"  {field['key']} = {told or '-'}  ({_about(field, kind)})")
    for field in settings["secret_fields"]:
        told = "set" if field["key"] in there else "not set"
        print(f"  {field['key']}: {told}  ({_about(field, 'secret')})")


def _about(field: dict[str, Any], kind: str) -> str:
    return ", ".join((str(field["title"]), kind, *(["required"] if field.get("required") else [])))


def _set(args: argparse.Namespace) -> None:
    if not (args.values or args.secret or args.clear):
        raise CliError("give key=value, --secret KEY or --clear KEY")
    client = Client.from_env()
    path = _path(args.name, "settings")
    settings = client.get(path)
    kinds = {f["key"]: f["type"] for f in settings["fields"]}
    body: dict[str, Any] = {}
    for pair in args.values:
        key, equals, value = pair.partition("=")
        if not equals:
            raise CliError(f"{pair!r}: write it as key=value")
        if key not in kinds:
            raise CliError(f"{key!r} is not a setting of {args.name}; a secret goes in by --secret")
        body[key] = _typed(kinds[key], value)
    if args.secret:
        if not (given := sys.stdin.read().strip()):
            raise CliError(f"nothing came on stdin; to remove it use --clear {args.secret}")
        body[args.secret] = given
    if args.clear:
        if args.clear not in {f["key"] for f in settings["secret_fields"]}:
            raise CliError(f"{args.clear!r} is not a secret of {args.name}")
        body[args.clear] = ""
    client.request("PUT", path, body=body)
    print(f"saved {', '.join(body)}")


def _typed(kind: str, text: str) -> Any:
    """What was typed as the value a field of ``kind`` holds."""
    if text == "":
        return None
    if kind == "boolean":
        if text.lower() not in ("true", "false"):
            raise CliError(f"{text!r}: give true or false")
        return text.lower() == "true"
    if kind not in ("number", "list"):
        return text
    try:
        return json.loads(text)
    except ValueError:
        if kind == "list":
            return [part.strip() for part in text.split(",") if part.strip()]
        raise CliError(f"{text!r} is not a number") from None


def _run(args: argparse.Namespace) -> None:
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv:
        raise CliError("give the command after --")
    Client.from_env().get(_path(args.name))  # says so when there is no such plugin
    kept = read_secrets(config.secrets_path()).get("plugins", {}).get(args.name, {})
    try:
        os.execvpe(argv[0], argv, {**os.environ, **kept})
    except OSError as exc:
        raise CliError(f"{argv[0]}: {exc.strerror}") from None


def _connect(args: argparse.Namespace) -> None:
    result = Client.from_env().post(_path(args.name, "connect"), {}, timeout=CHECK_WAIT)
    if not result["ok"]:
        raise CliError(f"{args.name} does not work yet: {result['text']}")
    told = "  ".join(part for part in (result.get("account"), result["text"]) if part)
    print(f"{_line(result['plugin'])}  works{f': {told}' if told else ''}")


def _disable(args: argparse.Namespace) -> None:
    print(_line(Client.from_env().post(_path(args.name, "disable"), {})))


def _allow(args: argparse.Namespace) -> None:
    actions: dict[str, str] = {}
    for pair in args.action:
        action, _, mode = pair.partition("=")
        if mode not in MODES:
            raise CliError(f"{pair!r}: write it as name=allow, name=ask or name=off")
        actions[action] = mode
    name = urllib.parse.quote(args.name, safe="")
    body: dict[str, Any] = {"on": not args.off}
    if actions:
        body["actions"] = actions
    path = f"/api/agents/{urllib.parse.quote(args.bot, safe='')}/plugins/{name}"
    view = Client.from_env().patch(path, body)
    print(f"{args.bot}  {args.name}  {'on' if view['on'] else 'off'}")
    for action in view["actions"]:
        print(f"  {action['id'].partition('.')[2]}  {action['mode']}  {action['title']}")


def _search(args: argparse.Namespace) -> None:
    for entry in Client.from_env().get("/api/market/entries", q=args.text)["items"]:
        there = "  (installed)" if entry["installed"] else ""
        print(f"{entry['id']}  {entry['name']}  {entry['desc']}{there}")


def _install(args: argparse.Namespace) -> None:
    entry = urllib.parse.quote(args.entry, safe="")
    client = Client.from_env()
    result = client.post(f"/api/market/entries/{entry}/install", {}, timeout=300)
    print(_line(result["plugin"]))


def _reload(args: argparse.Namespace) -> None:
    print(_line(Client.from_env().post(_path(args.name, "reload"), {})))


def _line(item: dict[str, Any]) -> str:
    state = "broken" if item.get("error") else "on" if item["enabled"] else "off"
    problem = f"  {item['sub']}" if item.get("error") and item.get("sub") else ""
    return f"{item['id']}  {state}  {item['name']}{problem}"
