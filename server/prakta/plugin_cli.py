"""``prakta plugin`` verbs, for writing a plugin.

``new``, ``check`` and ``try`` work on a folder without the server; ``list``
and ``reload`` ask it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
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

from .conversation_cli import Client, CliError


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    plugin = commands.add_parser("plugin", help="start, check, try, list and reload plugins")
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
    commands = {"new": _new, "check": _check, "try": _try, "list": _list, "reload": _reload}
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


def _reload(args: argparse.Namespace) -> None:
    name = urllib.parse.quote(args.name, safe="")
    print(_line(Client.from_env().post(f"/api/plugins/{name}/reload", {})))


def _line(item: dict[str, Any]) -> str:
    state = "broken" if item.get("error") else "on" if item["enabled"] else "off"
    problem = f"  {item['sub']}" if item.get("error") and item.get("sub") else ""
    return f"{item['id']}  {state}  {item['name']}{problem}"
