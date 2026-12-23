"""``prakta output`` verbs: hand files to the owner, list them, get them back.

``add`` reads the file where the command runs and sends it to the server; a
Bot's or Worker's shell says in its environment whose output it is.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tarfile
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from prakta.config import CONVERSATION_ENV

from .conversation_cli import Client, CliError

UPLOAD_TIMEOUT = 300
MAX_BYTES = 50 * 1024 * 1024


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    output = commands.add_parser("output", help="hand files to the owner to look at")
    sub = output.add_subparsers(dest="output_command", required=True)

    add = sub.add_parser("add", help="hand over a file, or a folder with an index.html")
    add.add_argument("path")
    add.add_argument("--title", help="short name the owner sees; the file name without it")
    add.add_argument("--replaces", metavar="OUTPUT", help="the output this is a new version of")
    add.add_argument(
        "--worker", metavar="SESSION", help="take the file from this Worker's directory"
    )
    _session(add)

    lst = sub.add_parser("list", help="list what was handed over here")
    _session(lst)

    show = sub.add_parser("show", help="one output and its versions")
    show.add_argument("output_id")
    show.add_argument("--json", action="store_true")

    get = sub.add_parser("get", help="save an output's files into a folder")
    get.add_argument("output_id")
    get.add_argument("folder")
    get.add_argument("--version", type=int, help="without it, the latest")


def _session(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--conversation", help=f"whose output; without it, {CONVERSATION_ENV}")
    parser.add_argument("--json", action="store_true")


def run(args: argparse.Namespace) -> None:
    commands = {"add": _add, "list": _list, "show": _show, "get": _get}
    try:
        commands[args.output_command](Client.from_env(), args)
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _whose(args: argparse.Namespace) -> str:
    session = args.conversation or os.environ.get(CONVERSATION_ENV)
    if not session:
        raise CliError("say whose output it is with --conversation <id>")
    return urllib.parse.quote(session, safe="")


def _add(client: Client, args: argparse.Namespace) -> None:
    params = {"title": args.title, "replaces": args.replaces}
    if args.worker:
        whose = urllib.parse.quote(args.worker, safe="")
        params |= {"name": args.path, "from_worker": "true"}
        data = b""
    else:
        whose = _whose(args)
        data, more = _read(Path(args.path).expanduser())
        params |= more
    view = client.upload(f"/api/sessions/{whose}/outputs", data, params, timeout=UPLOAD_TIMEOUT)
    if args.json:
        _print_json(view)
        return
    print(f"handed over {_line(view)}")


def _read(path: Path) -> tuple[bytes, dict[str, str]]:
    """What to send for ``path`` and how to name it."""
    if path.is_file():
        if path.stat().st_size > MAX_BYTES:
            raise CliError(f"{path} is larger than {MAX_BYTES // 1024 // 1024} MB")
        return path.read_bytes(), {"name": path.name}
    if not path.is_dir():
        raise CliError(f"no such file: {path}")
    if not (path / "index.html").is_file():
        raise CliError(f"{path} has no index.html; hand other files over one by one")
    packed = io.BytesIO()
    size = 0
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for file in sorted(path.rglob("*")):
            if file.is_file() and not file.is_symlink():
                size += file.stat().st_size
                if size > MAX_BYTES:
                    raise CliError(f"{path} is larger than {MAX_BYTES // 1024 // 1024} MB")
                tar.add(file, file.relative_to(path).as_posix(), recursive=False)
    return packed.getvalue(), {"name": path.resolve().name, "folder": "true"}


def _list(client: Client, args: argparse.Namespace) -> None:
    items = client.get(f"/api/sessions/{_whose(args)}/outputs")["items"]
    if args.json:
        _print_json(items)
        return
    for view in items:
        print(_line(view))
    if not items:
        print("nothing handed over yet")


def _show(client: Client, args: argparse.Namespace) -> None:
    view = client.get(f"/api/outputs/{urllib.parse.quote(args.output_id, safe='')}")
    if args.json:
        _print_json(view)
        return
    print(_line(view))
    for version in view["versions"]:
        made_by = version["made_by"]
        print(f"  {version['version']}  {version['name']}  {made_by['kind']} {made_by['id']}")


def _get(client: Client, args: argparse.Namespace) -> None:
    folder = Path(args.folder).expanduser()
    where = f"/api/outputs/{urllib.parse.quote(args.output_id, safe='')}"
    view = client.get(where)
    version = args.version or view["version"]
    found = next((v for v in view["versions"] if v["version"] == version), None)
    if found is None:
        raise CliError(f"{args.output_id} has no version {version}")
    data = client.download(f"{where}/download", {"version": version}, timeout=UPLOAD_TIMEOUT)
    folder.mkdir(parents=True, exist_ok=True)
    if not found["folder"]:
        (folder / found["name"]).write_bytes(data)
        print(folder / found["name"])
        return
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(folder)
    print(folder / "index.html")


def _line(view: dict[str, Any]) -> str:
    version = f"  v{view['version']}" if view["version"] else ""
    return f"{view['id']}{version}  {view['kind']}  {view['title']}"


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))
