"""``plugin``: set one up, add one, write one."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from prakta import config

from .client import read_secrets
from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import lines, part

MODES = ("allow", "ask", "off")
PARTS = ("action", "models", "opener", "view")
#: The server gives a plugin's own check a minute.
CHECK_WAIT = 90
INSTALL_WAIT = 300

PLUGIN = Param("id", "The plugin.", required=True, bare=True, shown="PLUGIN")
FOLDER = Param("folder", "The plugin's folder.", required=True, bare=True)


def _path(id: str, *rest: str) -> str:
    return "/".join(("/api/plugins", part(id), *rest))


def _line(item: Mapping[str, Any]) -> str:
    state = "broken" if item.get("error") else "on" if item["enabled"] else "off"
    problem = f"  {item['sub']}" if item.get("error") and item.get("sub") else ""
    return f"{item['id']}  {state}  {item['name']}{problem}"


async def list_(here: Here) -> Reply:
    items = (await here.api.get("/api/plugins"))["items"]
    return Reply(lines(map(_line, items), none="no plugins"), items)


async def show(here: Here, id: str) -> Reply:
    item = await here.api.get(_path(id))
    settings = await here.api.get(_path(id, "settings"))
    accounts = (await here.api.get(_path(id, "accounts"), timeout=CHECK_WAIT))["items"]
    said = [_line(item), *filter(None, [item.get("desc")]), f"folder: {item['path']}"]
    if guide := (item["manifest"].get("setup") or {}).get("guide"):
        said.append(f"guide: {Path(item['path']) / guide}")
    said += [f"problem: {problem}" for problem in item["problems"]]
    said += [f"account {_account_line(account)}" for account in accounts]
    values, there = settings["values"], set(settings["secrets_configured"])
    for field in settings["fields"]:
        value = values.get(field["key"], field.get("default"))
        choices = "|".join(str(o.get("value", "")) for o in field.get("options") or [])
        shown = "-" if value in (None, "") else json.dumps(value, ensure_ascii=False)
        said.append(f"  {field['key']} = {shown}  ({_about(field, field['type'], choices)})")
    for field in settings["secret_fields"]:
        state = "set" if field["key"] in there else "not set"
        said.append(f"  {field['key']}: {state}  ({_about(field, 'secret')})")
    return Reply("\n".join(said), {"plugin": item, "settings": settings, "accounts": accounts})


def _account_line(account: Mapping[str, Any]) -> str:
    state = "signed in" if account["ok"] else "not signed in"
    if account["incomplete"]:
        state += ", something is missing"
    if (account["sign_in"] or {}).get("state") == "waiting":
        state = f"waiting for the owner to confirm at {account['sign_in']['url']}"
    return "  ".join(
        filter(
            None,
            (account["name"], state, account["title"], account["account"], account["text"]),
        )
    )


def _about(field: Mapping[str, Any], *kind: str) -> str:
    needed = "required" if field.get("required") else ""
    return ", ".join(filter(None, (str(field["title"]), " ".join(filter(None, kind)), needed)))


async def update(
    here: Here, id: str, values: Sequence[str] = (), secret: str = "", clear: str = ""
) -> Reply:
    if not (values or secret or clear):
        raise CommandError("give key=value, --secret KEY or --clear KEY")
    settings = await here.api.get(_path(id, "settings"))
    kinds = {field["key"]: field["type"] for field in settings["fields"]}
    secrets = {field["key"] for field in settings["secret_fields"]}
    body: dict[str, Any] = {}
    for pair in values:
        key, equals, value = pair.partition("=")
        if not equals:
            raise CommandError(f"{pair!r}: write it as key=value")
        if key not in kinds:
            raise CommandError(f"{key!r} is not a setting of {id}; a secret goes in by --secret")
        body[key] = _typed(kinds[key], value)
    for key in filter(None, (secret, clear)):
        if key not in secrets:
            raise CommandError(f"{key!r} is not a secret of {id}")
    if secret:
        if not (given := here.read_input().strip()):
            raise CommandError(f"nothing came on stdin; to remove it use --clear {secret}")
        body[secret] = given
    if clear:
        body[clear] = ""
    await here.api.put(_path(id, "settings"), body)
    return Reply(f"saved {', '.join(body)}", sorted(body))


def _typed(kind: str, text: str) -> Any:
    """What was typed as the value a field of ``kind`` holds."""
    if text == "":
        return None
    if kind == "boolean":
        if text.lower() not in ("true", "false"):
            raise CommandError(f"{text!r}: give true or false")
        return text.lower() == "true"
    if kind not in ("number", "list"):
        return text
    try:
        return json.loads(text)
    except ValueError:
        if kind == "list":
            return [item.strip() for item in text.split(",") if item.strip()]
        raise CommandError(f"{text!r} is not a number") from None


async def enable(here: Here, id: str) -> Reply:
    result = await here.api.post(_path(id, "connect"), timeout=CHECK_WAIT)
    if not result["ok"]:
        raise CommandError(f"{id} does not work yet: {result['text']}")
    told = "  ".join(filter(None, (result.get("account"), result["text"])))
    return Reply(f"{_line(result['plugin'])}  works{f': {told}' if told else ''}", result)


async def login(here: Here, id: str, account: str = "") -> Reply:
    manifest = (await here.api.get(_path(id)))["manifest"]
    names = [a["name"] for a in manifest.get("accounts") or []]
    if not names:
        raise CommandError(f"{id} signs in to nothing; set it up with its settings")
    if not account and len(names) > 1:
        raise CommandError(f"which account: {' or '.join(names)}")
    where = _path(id, "accounts", part(account or names[0]), "sign-in")
    result = await here.api.post(where, timeout=CHECK_WAIT)
    now = result["sign_in"]
    if now["state"] == "failed":
        raise CommandError(f"could not sign in: {now['text']}")
    if now["state"] == "waiting":
        minutes = max(1, round((now["expires_at"] - time.time()) / 60))
        return Reply(
            f"{now['url']}\nThe owner opens this address within {minutes} minutes and confirms: "
            f"{now['text'] or result['title']}. It is done by itself then; "
            f"`prakta plugin show {id}` says how it went.",
            result,
        )
    return Reply(_account_line(result), result)


async def disable(here: Here, id: str) -> Reply:
    item = await here.api.post(_path(id, "disable"))
    return Reply(_line(item), item)


async def allow(
    here: Here, id: str, bot: str, enabled: bool = True, action: Sequence[str] = ()
) -> Reply:
    actions: dict[str, str] = {}
    for pair in action:
        name, _, mode = pair.partition("=")
        if mode not in MODES:
            raise CommandError(f"{pair!r}: write it as name=allow, name=ask or name=off")
        actions[name] = mode
    body: dict[str, Any] = {"on": enabled} | ({"actions": actions} if actions else {})
    view = await here.api.patch(f"/api/agents/{part(bot)}/plugins/{part(id)}", body)
    said = [f"{bot}  {id}  {'on' if view['on'] else 'off'}"]
    for made in view["actions"]:
        said.append(f"  {made['id'].partition('.')[2]}  {made['mode']}  {made['title']}")
    return Reply("\n".join(said), view)


async def run(here: Here, id: str, command: Sequence[str]) -> Reply:
    await here.api.get(_path(id))  # says so when there is no such plugin
    kept = read_secrets(config.secrets_path()).get("plugins", {}).get(id, {})
    try:
        os.execvpe(command[0], list(command), {**os.environ, **kept})
    except OSError as exc:
        raise CommandError(f"{command[0]}: {exc.strerror}") from None


async def search(here: Here, text: str = "") -> Reply:
    items = (await here.api.get("/api/market/entries", q=text))["items"]
    shown = (
        f"{e['id']}  {e['name']}  {e['desc']}{'  (installed)' if e['installed'] else ''}"
        for e in items
    )
    return Reply(lines(shown, none="nothing found"), items)


async def install(here: Here, id: str) -> Reply:
    path = f"/api/market/entries/{part(id)}/install"
    result = await here.api.post(path, timeout=INSTALL_WAIT)
    return Reply(_line(result["plugin"]), result)


async def reload(here: Here, id: str) -> Reply:
    item = await here.api.post(_path(id, "reload"))
    return Reply(_line(item), item)


# -- writing one: on a folder, without the server -------------------------------------


async def new(here: Here, id: str, title: str = "") -> Reply:
    from prakta.plugins import PluginProblem, new_folder

    try:
        folder = new_folder(config.data_dir() / "plugins", id, title)
    except PluginProblem as exc:
        raise CommandError(str(exc)) from exc
    return Reply(str(folder), {"folder": str(folder)})


async def check(here: Here, folder: str) -> Reply:
    from prakta.plugins import check_folder

    if problems := check_folder(here.path(folder)):
        raise CommandError("this plugin does not load:\n" + "\n".join(f"  {p}" for p in problems))
    return Reply("ok: the manifest is right and its code loads", {"ok": True})


async def try_(
    here: Here,
    folder: str,
    part: str,
    name: str,
    input: str = "",
    settings: str = "",
    file: str = "",
) -> Reply:
    from prakta.plugins import InvalidSettings, PluginProblem, try_part

    try:
        result = await try_part(
            here.path(folder),
            part,
            name,
            values=_object("--input", input),
            settings=_object("--settings", settings),
            file=here.path(file) if file else None,
        )
    except (PluginProblem, InvalidSettings) as exc:
        raise CommandError(str(exc)) from exc
    return Reply(json.dumps(result, ensure_ascii=False, indent=2), result)


def _object(option: str, text: str) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except ValueError as exc:
        raise CommandError(f"{option}: {exc}") from None
    if not isinstance(value, dict):
        raise CommandError(f"{option} takes a JSON object")
    return value


PLUGINS = Noun(
    "plugin",
    "connects a service, a coding engine, models, a page or a tool",
    (
        Command("plugin", "list", "every plugin and whether it is on", list_),
        Command(
            "plugin",
            "show",
            "its settings, which secrets are missing, its problems and its guide",
            show,
            (PLUGIN,),
        ),
        Command(
            "plugin",
            "update",
            "save settings; a secret is read from stdin",
            update,
            (
                PLUGIN,
                Param(
                    "values", "An empty value resets it.", bare=True, many=True, shown="key=value"
                ),
                Param("secret", "Save what comes on stdin as this secret.", shown="KEY"),
                Param("clear", "Remove this secret.", shown="KEY"),
            ),
        ),
        Command("plugin", "enable", "check that it works, and turn it on if so", enable, (PLUGIN,)),
        Command(
            "plugin",
            "login",
            "sign in to one of its accounts: prints the address the owner has to open",
            login,
            (PLUGIN, Param("account", "Which one, if it has several.", bare=True)),
        ),
        Command("plugin", "disable", "turn it off", disable, (PLUGIN,)),
        Command(
            "plugin",
            "allow",
            "what one Bot may use of it",
            allow,
            (
                PLUGIN,
                Param("bot", "The Bot.", required=True),
                Param("enabled", "All of it or nothing.", bool, on_off=True),
                Param("action", "One action, repeatable.", many=True, shown="name=allow|ask|off"),
            ),
        ),
        Command(
            "plugin",
            "run",
            "run a program with its secrets in the environment, under their keys",
            run,
            (
                PLUGIN,
                Param(
                    "command", "After --.", required=True, bare=True, many=True, shown="-- COMMAND"
                ),
            ),
        ),
        Command(
            "plugin",
            "search",
            "what the plugin sources offer",
            search,
            (Param("text", "Only entries with this in them.", bare=True),),
        ),
        Command(
            "plugin",
            "install",
            "install one of those",
            install,
            (Param("id", "Its id there.", required=True, bare=True, shown="ENTRY"),),
        ),
        Command(
            "plugin",
            "reload",
            "look at its folder again, also for a new one",
            reload,
            (PLUGIN,),
        ),
        Command(
            "plugin",
            "new",
            "make a folder with a small plugin that works",
            new,
            (
                Param(
                    "id",
                    "Small letters, digits, - and _; it cannot change later.",
                    required=True,
                    bare=True,
                    shown="PLUGIN",
                ),
                Param("title", "What the owner sees."),
            ),
        ),
        Command("plugin", "check", "is its manifest right, does its code load", check, (FOLDER,)),
        Command(
            "plugin",
            "try",
            "run one part of it and print what it gives",
            try_,
            (
                FOLDER,
                Param("part", "Which kind.", required=True, bare=True, choices=PARTS),
                Param("name", "Which one.", required=True, bare=True),
                Param("input", "An action's input.", shown="JSON"),
                Param("settings", "The settings to run it with.", shown="JSON"),
                Param("file", "The file for an opener."),
            ),
        ),
    ),
)
