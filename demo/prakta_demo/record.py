"""``prakta-demo record``: what a served demo world answers, as the data the
shell's tests and its mock mode run on.

Ids get the world's readable names back, and nothing of the machine it ran
on stays in: paths, host and user names, addresses.
"""

from __future__ import annotations

import getpass
import json
import re
import socket
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

OUT = Path(__file__).resolve().parents[2] / "web" / "shell" / "src" / "mock" / "world.json"

FIXED = (
    "/api/auth/session",
    "/api/tree",
    "/api/overview",
    "/api/asks?state=open",
    "/api/sessions",
    "/api/agents",
    "/api/actions",
    "/api/events",
    "/api/views",
    "/api/plugins",
    "/api/machines",
    "/api/projects",
    "/api/workers",
    "/api/models",
    "/api/settings/general",
    "/api/settings/appearance",
    "/api/settings/about",
    "/api/usage",
    "/api/skills",
    "/api/schedules",
    "/api/bindings",
    "/api/bindings/unbound",
    "/api/channels",
    "/api/market/sources",
    "/api/market/entries",
    "/api/owner/profile",
    "/api/tasks",
)
OF_AGENT = ("", "/files", "/files/soul", "/history", "/memories", "/plugins", "/chats",
            "/chats/people")  # fmt: skip
OF_SESSION = ("", "/entries", "/outputs", "/views", "/memories", "/action-runs", "/trace")
#: Conversations opened in tests, by world id; the others are only listed.
CONVERSATIONS = ("dm-main", "cs-group", "cs-user1", "w502", "wquota")
BRANCHES = ("fix-502", "quota-reset-hint")
#: The task whose steps are opened in tests, and how many of its calls' contexts.
TRACED = "k-quota"
CONTEXTS = 1
#: The skill whose files are opened in tests.
SKILL = "cs:relaydesk-ops"
#: Long enough to be replaced wherever they stand in a text.
LONG_ID = re.compile(r"^(chat|task|job|sch|w|o|a)-[\w:.-]{6,}$")


def _reader(server: str, token: str) -> Callable[[str], Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def read(path: str) -> Any:
        request = urllib.request.Request(
            server.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"}
        )
        with opener.open(request) as answer:
            data = answer.read()
        return json.loads(data) if path.startswith("/api/") else data.decode()

    return read


def _paths(read: Callable[[str], Any], ids: dict[str, str]) -> Iterable[str]:
    yield from FIXED
    for agent in read("/api/agents")["items"]:
        yield from (f"/api/agents/{agent['id']}{rest}" for rest in OF_AGENT)
        # Made when it is first opened.
        main_chat = agent["dm_session_id"] or f"dm-{agent['id']}"
        yield from (f"/api/sessions/{main_chat}{rest}" for rest in ("", "/entries"))
        for memory in read(f"/api/agents/{agent['id']}/memories")["items"]:
            yield f"/api/agents/{agent['id']}/memories/{quote(memory['file'], safe='')}"
    skill = next(s for s in read("/api/skills")["items"] if s["id"] == SKILL)
    for file in skill["files"]:
        yield f"/api/skills/{quote(SKILL)}/files/{quote(file['path'], safe='')}"
    for plugin in read("/api/plugins")["items"]:
        yield f"/api/plugins/{plugin['id']}"
        yield f"/api/plugins/{plugin['id']}/settings"
    yield from (f"/api/views/{view['id']}" for view in read("/api/views")["items"])
    tasks = [task["id"] for task in read("/api/tasks")["items"]]
    yield from (f"/api/tasks/{task}" for task in tasks)
    for session in [*tasks, *(ids[c] for c in CONVERSATIONS)]:
        yield from (f"/api/sessions/{session}{rest}" for rest in OF_SESSION)
        for output in read(f"/api/sessions/{session}/outputs")["items"]:
            yield f"/api/outputs/{output['id']}"
    trace = f"/api/sessions/{ids[TRACED]}/trace"
    steps = read(trace)["steps"]
    yield from (f"{trace}/{quote(step['id'], safe='')}" for step in steps)
    calls = [step["id"] for step in steps if step["kind"] == "model"]
    yield from (f"{trace}/{quote(call, safe='')}/context" for call in calls[-CONTEXTS:])
    yield "/api/projects/relaydesk/branches"
    yield "/api/projects/relaydesk/notes"
    yield "/api/projects/relaydesk/branches/main/files"
    for branch in BRANCHES:
        yield from (
            f"/api/projects/relaydesk/branches/{branch}/{part}"
            for part in ("diff", "status", "files", "sessions")
        )


def _names(ids: dict[str, str], answers: dict[str, Any]) -> dict[str, str]:
    """Real id -> readable id, for what has a made-up one."""
    names = {real: world for world, real in ids.items() if LONG_ID.match(real)}
    names |= {ids[t]: t for t in ids if re.fullmatch(r"t\d+", ids[t])}
    asks = answers["/api/asks?state=open"]["items"]
    for ask in sorted(asks, key=lambda a: str(a["question"])):
        names[ask["id"]] = f"ask-{names.get(ask['session_id'], ask['session_id'])}"
    for path, answer in answers.items():
        if path.endswith("/outputs"):
            for output in answer["items"]:
                if output["id"].startswith("changes-"):  # named after its Worker session
                    continue
                home = names.get(output["session_id"], output["session_id"])
                names.setdefault(output["id"], f"o-{str(home).removeprefix('k-')}")
    return names


def _cleaner(
    names: dict[str, str], homes: list[str], home: Path, root: Path
) -> Callable[[Any], Any]:
    long = sorted((n for n in names if LONG_ID.match(n)), key=len, reverse=True)
    pattern = re.compile("|".join(map(re.escape, long)))
    private = {
        **dict.fromkeys(homes, "/home/owner"),
        str(home): "/home/owner/.prakta",
        str(root): "/home/owner/prakta",
        str(Path.home()): "/home/owner",
        socket.gethostname(): "dev",
        getpass.getuser(): "owner",
    }

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {clean(k): clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if not isinstance(value, str):
            return value
        if value in names:
            return names[value]
        value = pattern.sub(lambda m: names[m[0]], value)
        for real, shown in private.items():
            value = value.replace(real, shown)
        return re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}:\d+\b", "prakta.example", value)

    return clean


def record(server: str, home: Path, out: Path = OUT) -> None:
    """``home`` is the served instance's PRAKTA_HOME."""
    token = str(json.loads((home / "secrets.json").read_text())["owner_token"])
    ids = {str(k): str(v) for k, v in json.loads((home / "demo-ids.json").read_text()).items()}
    read = _reader(server, token)
    answers: dict[str, Any] = {}
    files: dict[str, str] = {}
    for path in _paths(read, ids):
        try:
            answers[path] = read(path)
        except urllib.error.HTTPError as refused:
            if refused.code != 404:
                raise
            continue
        for version in answers[path].get("versions", []) if "/outputs/" in path else []:
            if url := version.get("url"):
                files[path.rsplit("/", 1)[-1]] = read(url)
                version["url"] = "/files/" + path.rsplit("/", 1)[-1]
    homes = [str(m["home"]) for m in answers["/api/machines"]["items"] if m.get("home")]
    clean = _cleaner(_names(ids, answers), homes, home, Path(__file__).resolve().parents[2])
    world = {
        # What the mock moves to its own now: when something last happened.
        "now": max(s["updated_at"] for s in answers["/api/sessions"]["items"]),
        "files": clean(files),
        "answers": clean(answers),
    }
    out.write_text(_one_line_each(world), encoding="utf-8")


def _one_line_each(world: dict[str, Any]) -> str:
    """JSON with every answer on a line of its own, so a diff names it."""
    parts = []
    for key, value in world.items():
        if isinstance(value, dict):
            rows = [f"{json.dumps(k)}:{_compact(v)}" for k, v in sorted(value.items())]
            value_text = "{\n" + ",\n".join(rows) + "\n}"
        else:
            value_text = _compact(value)
        parts.append(f"{json.dumps(key)}:{value_text}")
    return "{" + ",\n".join(parts) + "}\n"


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
