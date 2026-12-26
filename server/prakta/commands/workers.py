"""``worker``: a coding engine at work on a branch."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

from prakta_sdk import EFFORTS

from .client import ApiError
from .table import Command, CommandError, Here, Noun, Param, Reply
from .tasks import STEPS, TEXT
from .text import clip, lines, options, part

STATES = ("running", "waiting", "done", "failed", "interrupted", "cancelled")
WAIT_STEP = 2.0
STEP_CHARS = 300
#: Of a tool call's input, what says most about it.
MAIN_ARGS = ("command", "file_path", "path", "pattern", "query", "url", "description", "prompt")
COMES_BACK = "Its report, and any question it has, comes back here by itself."
#: Said to a Bot that looks after one at work.
NOT_YET = f"It is still at work. {COMES_BACK} End your turn instead of looking again."

WORKER = Param("id", "The Worker.", required=True, bare=True, shown="WORKER")


async def start(
    here: Here,
    title: str,
    prompt: str,
    project: str = "",
    branch: str = "",
    read_only: bool = False,
    worker: str = "",
    model: str = "",
    effort: str = "",
) -> Reply:
    known = [p["id"] for p in (await here.api.get("/api/projects"))["items"]]
    project = project or await _task_project(here) or await _usual_project(here, known)
    if project not in known:
        what = f"no project {project!r}" if project else "say which project"
        raise CommandError(f"{what}; there are: {', '.join(known) or 'none yet'}")
    body: dict[str, Any] = {
        "kind": "worker",
        "worker": worker or await _usual_worker(here),
        "title": title,
        "prompt": prompt,
        "project_id": project,
        "branch": await _branch(here, project, branch),
        "read_only": read_only,
        # A branch only to read from would be left behind each time.
        "in_place": read_only and not branch,
    }
    asked = {"conversation_id": here.conversation, "model": model, "effort": effort}
    session = await here.api.post(
        "/api/sessions", body | {key: value for key, value in asked.items() if value}
    )
    on = (session.get("place") or {}).get("branch") or session.get("branch")
    text = f"started {session['id']} on {project}/{on}"
    if here.conversation:
        text += f"\n{COMES_BACK}"
    return Reply(text, session)


async def _task_project(here: Here) -> str:
    if not here.conversation:
        return ""
    try:
        task = await here.api.get(f"/api/tasks/{part(here.conversation)}")
    except ApiError as exc:
        if exc.status == 404:
            return ""
        raise
    return task["project_id"] or ""


async def _usual_project(here: Here, known: Sequence[str]) -> str:
    """The only one there is, else where this conversation's last Worker is."""
    if len(known) == 1:
        return known[0]
    if not here.conversation:
        return ""
    items = (await here.api.get("/api/sessions", kind="worker", include_old="true"))["items"]
    return next(
        (s["project_id"] or "" for s in items if s.get("parent_session_id") == here.conversation),
        "",
    )


async def _branch(here: Here, project: str, name: str) -> dict[str, Any]:
    if not name:
        return {"mode": "new"}
    there = (await here.api.get(f"/api/projects/{part(project)}/branches"))["items"]
    names = {b["name"] for b in there}
    if name not in names:
        name = name.removeprefix(f"{project}/")  # as every list shows it
    return {"mode": "existing" if name in names else "new", "name": name}


async def _usual_worker(here: Here) -> str:
    """The owner's default, else the first one ready on some machine."""
    if usual := (await here.api.get("/api/settings/general")).get("default_coder"):
        return usual
    ids = [w["id"] for w in (await here.api.get("/api/workers"))["items"]]
    ready = {
        install["worker_id"]
        for machine in (await here.api.get("/api/machines"))["items"]
        for install in machine.get("workers") or []
        if install.get("state") == "installed" and install.get("logged_in") is not False
    }
    for worker_id in [i for i in ids if i in ready] or ids:
        return worker_id
    raise CommandError("no coding engine is set up; the owner turns one on under plugins")


async def list_(
    here: Here, state: str = "", project: str = "", task: str = "", limit: int = 30
) -> Reply:
    items = (
        await here.api.get(
            "/api/sessions", kind="worker", include_old="true", state=state, project_id=project
        )
    )["items"]
    if task:
        items = [s for s in items if s.get("parent_session_id") == task]
    shown = [line(session) for session in items[:limit]]
    if len(items) > limit:
        shown.append(f"(the latest {limit} of {len(items)}; see more with --limit)")
    return Reply(lines(shown, none="no Workers"), items[:limit])


async def show(here: Here, id: str, steps: int = STEPS, wait: float = 0) -> Reply:
    session = await _session(here, id)
    until = time.monotonic() + wait
    while session["status"] == "running" and (left := until - time.monotonic()) > 0:
        await asyncio.sleep(min(WAIT_STEP, left))
        session = await _session(here, id)
    records = (await here.api.get(f"/api/sessions/{part(id)}/worker-events"))["items"]
    asks = (await here.api.get(f"/api/sessions/{part(id)}/asks"))["items"]
    said = [line(session)]
    if branch := session.get("branch") or (session.get("place") or {}).get("branch"):
        said.append(f"branch: {session.get('project_id') or '?'}/{branch}")
    ended = _ended(session, records)
    if ended["failure"]:
        said.append(f"failure: {ended['failure']} {ended['message']}".rstrip())
    if shown := _steps(records, steps):
        said += ["", "last steps:", *shown]
    if asks:
        said += ["", "waits for an answer:", *(waiting(ask) for ask in asks)]
        said.append("Send it the answer; for a permission begin with allow or deny.")
    if ended["final_text"]:
        said += ["", "report:", ended["final_text"]]
    if session["status"] == "running" and session.get("parent_session_id") == here.conversation:
        said += ["", NOT_YET]
    data = {**session, **ended, "asks": asks, "events": records[-steps:] if steps else []}
    return Reply("\n".join(said), data)


async def _session(here: Here, id: str) -> dict[str, Any]:
    session = await here.api.get(f"/api/sessions/{part(id)}")
    if session["kind"] != "worker":
        raise CommandError(f"{id} is not a Worker")
    return session


def _ended(session: Mapping[str, Any], records: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """How the last run ended; nothing of it while the next one is under way."""
    if session["status"] in ("running", "waiting"):
        return {"final_text": "", "failure": "", "message": ""}
    event = next((r["event"] for r in reversed(records) if r["event"]["type"] == "ended"), {})
    return {
        key: str(event.get(key) or session.get(key) or "")
        for key in ("final_text", "failure", "message")
    }


def _steps(records: Sequence[Mapping[str, Any]], count: int) -> list[str]:
    shown = [text for record in records if (text := _step(record["event"]))]
    return shown[-count:] if count else []


def _step(event: Mapping[str, Any]) -> str:
    kind = event["type"]
    if kind == "said":
        return f"  said: {clip(event.get('text'), STEP_CHARS, one_line=True)}"
    if kind != "tool":
        return ""
    name = str(event.get("name") or "a tool")
    if event.get("phase") == "start":
        return f"  {name} {clip(_main_arg(event.get('arg') or {}), STEP_CHARS, one_line=True)}"
    if event.get("is_error"):
        return f"  {name} failed: {clip(event.get('result'), STEP_CHARS, one_line=True)}"
    return ""


def _main_arg(arg: Mapping[str, Any]) -> str:
    texts = [arg.get(key) for key in MAIN_ARGS] + list(arg.values())
    return next((t for t in texts if isinstance(t, str) and t), "")


def waiting(ask: Mapping[str, Any]) -> str:
    """What a Worker wants to know."""
    said = [str(ask.get("title") or "")]
    if ask.get("question") and ask["question"] not in said:
        said.append(str(ask["question"]))
    return "\n".join(
        [f"{ask['id']}  {' / '.join(filter(None, said))}", *options(ask, numbered=False)]
    )


async def send(here: Here, id: str, text: str, ask: str = "") -> Reply:
    await _session(here, id)
    asks = (await here.api.get(f"/api/sessions/{part(id)}/asks"))["items"]
    chosen = [a for a in asks if not ask or a["id"] == ask]
    if ask and not chosen:
        raise CommandError(f"{id} does not wait for {ask}")
    if len(chosen) > 1:
        each = "\n".join(map(waiting, chosen))
        raise CommandError(f"{id} waits for {len(chosen)} answers; name one with `ask`:\n{each}")
    if not chosen:
        await _tell(here, id, text)
        return Reply(f"sent to {id}. {COMES_BACK}", {"answered": None})
    [open_ask] = chosen
    reply, more = _answer(open_ask, text)
    await here.api.post(
        f"/api/sessions/{part(id)}/answer", {"ask_id": open_ask["id"], "text": reply}
    )
    if more:
        await _tell(here, id, more)
    said = f"answered {id}: {open_ask['title']} -> {reply}\n{COMES_BACK}"
    left = [a for a in asks if a is not open_ask]
    if left:
        said += "\nIt still waits for:\n" + "\n".join(map(waiting, left))
    return Reply(said, {"answered": open_ask["id"]})


async def _tell(here: Here, id: str, text: str) -> None:
    sender = {"conversation_id": here.conversation} if here.conversation else {}
    await here.api.post(f"/api/sessions/{part(id)}/messages", {"text": text, **sender})


def _answer(ask: Mapping[str, Any], text: str) -> tuple[str, str]:
    """The answer to ``ask`` in ``text``, and what else it says."""
    if ask["kind"] == "permission":
        said = re.match("(allow|deny)\\b[\\s,.:;\uff0c\u3002\uff1a]*", text.strip(), re.IGNORECASE)
        if said is None:
            raise CommandError(
                f"it asks for a permission; begin with allow or deny:\n{waiting(ask)}"
            )
        return said.group(1).lower(), text.strip()[said.end() :]
    return text, ""


async def stop(here: Here, id: str) -> Reply:
    await _session(here, id)
    session = await here.api.post(f"/api/sessions/{part(id)}/stop")
    return Reply(f"stopped {line(session)}\nA message to it goes on with it.", session)


def line(session: Mapping[str, Any]) -> str:
    title = session.get("title") or session.get("branch") or ""
    return f"{session['id']}  {session['status']}  {session.get('worker') or '?'}  {title}"


START = Command(
    "worker",
    "start",
    "start a coding engine on a branch of a project",
    start,
    (
        Param("title", "A few words naming the work, in the owner's language.", required=True),
        Param(
            "prompt",
            "The work, complete on its own: background, what to change, how to check it. Name "
            "files by their path within the project: it works in a checkout of its own.",
            required=True,
            from_file=True,
        ),
        Param(
            "project",
            "The project; without it, the task's, or the only one there is.",
            shown="PROJECT",
        ),
        Param(
            "branch",
            "The branch to work on, made when there is none of that name: two to four English "
            "words such as fix-quota-hint. Without it, a new one.",
        ),
        Param(
            "read_only",
            "It only reads and reports: a branch you name, else the owner's own checkout, "
            "uncommitted changes and all.",
            bool,
        ),
        Param("worker", "The engine; without it, the owner's usual one.", shown="ENGINE"),
        Param("model", "The engine's model; without it, its own default."),
        Param("effort", "How hard it thinks.", choices=tuple(EFFORTS)),
    ),
)
SHOW = Command(
    "worker",
    "show",
    "how far it is, what it waits for, its report",
    show,
    (
        WORKER,
        Param("steps", f"How many of its last steps ({STEPS}).", int, shown="N"),
        Param(
            "wait",
            "For scripts: wait up to so long while it runs.",
            float,
            shown="SECONDS",
            typed_only=True,
        ),
    ),
)
SEND = Command(
    "worker",
    "send",
    "answer what it waits for, or give it more to do, also after it finished",
    send,
    (
        WORKER,
        TEXT,
        Param("ask", "Which question, when it waits for several answers."),
    ),
)
STOP = Command("worker", "stop", "stop it; its branch stays as it is", stop, (WORKER,))

WORKERS = Noun(
    "worker",
    "a coding engine at work on a branch, started by a task",
    (
        Command(
            "worker",
            "list",
            "the latest started first",
            list_,
            (
                Param("state", "Only those.", choices=STATES),
                Param("project", "Only in this project."),
                Param("task", "Only those this task started."),
                Param("limit", "How many (30).", int, shown="N"),
            ),
        ),
        SHOW,
        START,
        SEND,
        STOP,
    ),
)
