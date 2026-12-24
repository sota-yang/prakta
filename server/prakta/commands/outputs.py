"""``output``: files handed to the owner to look at."""

from __future__ import annotations

import asyncio
import io
import tarfile
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import lines, part

TIMEOUT = 300
#: As the server takes them (``prakta.outputs``).
MAX_BYTES = 50 * 1024 * 1024
MAX_FILES = 2000

OUTPUT = Param("id", "The output.", required=True, bare=True, shown="OUTPUT")


async def add(
    here: Here, path: str, title: str = "", replaces: str = "", worker: str = ""
) -> Reply:
    params = {"title": title, "replaces": replaces}
    if worker:
        whose, data = worker, b""
        params |= {"name": path, "from_worker": "true"}
    else:
        whose = _whose(here, "")
        # A tool runs on the server's own loop.
        data, named = await asyncio.to_thread(_read, here.path(path))
        params |= named
    view = await here.api.upload(
        f"/api/sessions/{part(whose)}/outputs", data, params, timeout=TIMEOUT
    )
    return Reply(f"handed over {_line(view)}", view)


def _whose(here: Here, given: str) -> str:
    if whose := given or here.conversation:
        return whose
    raise CommandError("an output belongs to a task: run this in one")


def _read(path: Path) -> tuple[bytes, dict[str, str]]:
    """What to send for ``path`` and how to name it."""
    if path.is_file():
        if path.stat().st_size > MAX_BYTES:
            raise CommandError(f"{path} is larger than {MAX_BYTES // 1024 // 1024} MB")
        return path.read_bytes(), {"name": path.name}
    if not path.is_dir():
        raise CommandError(f"no such file: {path}")
    if not (path / "index.html").is_file():
        raise CommandError(f"{path} has no index.html; hand other files over one by one")
    files: list[Path] = []
    size = 0
    for file in path.rglob("*"):
        if file.is_file() and not file.is_symlink():
            files.append(file)
            size += file.stat().st_size
        if len(files) > MAX_FILES:
            raise CommandError(f"{path} has more than {MAX_FILES} files; hand over the page alone")
        if size > MAX_BYTES:
            raise CommandError(f"{path} is larger than {MAX_BYTES // 1024 // 1024} MB")
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for file in sorted(files):
            tar.add(file, file.relative_to(path).as_posix(), recursive=False)
    return packed.getvalue(), {"name": path.resolve().name, "folder": "true"}


async def list_(here: Here, task: str = "") -> Reply:
    items = (await here.api.get(f"/api/sessions/{part(_whose(here, task))}/outputs"))["items"]
    return Reply(lines(map(_line, items), none="nothing handed over yet"), items)


async def show(here: Here, id: str) -> Reply:
    view = await here.api.get(f"/api/outputs/{part(id)}")
    said = [_line(view)]
    for version in view["versions"]:
        by = version["made_by"]
        said.append(f"  v{version['version']}  {version['name']}  {by['kind']} {by['id']}")
    return Reply("\n".join(said), view)


async def get(here: Here, id: str, folder: str, version: int = 0) -> Reply:
    where = f"/api/outputs/{part(id)}"
    view = await here.api.get(where)
    version = version or view["version"]
    found = next((v for v in view["versions"] if v["version"] == version), None)
    if found is None:
        raise CommandError(f"{id} has no version {version}")
    data = await here.api.download(f"{where}/download", {"version": version}, timeout=TIMEOUT)
    target = here.path(folder)
    target.mkdir(parents=True, exist_ok=True)
    file = target / ("index.html" if found["folder"] else found["name"])
    if found["folder"]:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(target)
    else:
        file.write_bytes(data)
    return Reply(str(file), {"file": str(file), "version": version})


async def delete(here: Here, id: str) -> Reply:
    await here.api.delete(f"/api/outputs/{part(id)}")
    return Reply(f"deleted {id}")


def _line(view: Mapping[str, Any]) -> str:
    version = f"  v{view['version']}" if view["version"] else ""
    return f"{view['id']}{version}  {view['kind']}  {view['title']}"


ADD = Command(
    "output",
    "add",
    "hand the owner a file, or a folder with an index.html as a page",
    add,
    (
        Param("path", "The file or folder, best by its full path.", required=True, bare=True),
        Param("title", "What the owner sees, in their language; without it, the file's name."),
        Param("replaces", "The output this is a new version of.", shown="OUTPUT"),
        Param("worker", "Take the file from this Worker's folder, on whatever machine that is."),
    ),
)

OUTPUTS = Noun(
    "output",
    "a file handed to the owner to look at and comment on",
    (
        Command(
            "output",
            "list",
            "what was handed over in a task",
            list_,
            (Param("task", "Without it, the one this runs in."),),
        ),
        Command("output", "show", "its versions", show, (OUTPUT,)),
        ADD,
        Command(
            "output",
            "get",
            "save its files into a folder",
            get,
            (
                OUTPUT,
                Param("folder", "Made when it is not there.", required=True, bare=True),
                Param("version", "Without it, the latest.", int, shown="N"),
            ),
        ),
        Command("output", "delete", "take it back", delete, (OUTPUT,)),
    ),
)
