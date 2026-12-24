"""``task``: open one, follow it, say more in it."""

from __future__ import annotations

from typing import Any

from .client import ApiError
from .table import Command, CommandError, Here, Noun, Param, Reply
from .text import entry_line, lines, options, part

STATES = ("waiting", "running", "done")
STEPS = 5

TASK = Param("id", "The task.", required=True, bare=True, shown="TASK")
TEXT = Param("text", "What to say.", required=True, from_file=True)


async def start(here: Here, title: str, prompt: str, bot: str = "", project: str = "") -> Reply:
    asked = {
        "prompt": prompt,
        "title": title,
        "bot_id": bot,
        "project_id": project,
        "asked_in": here.conversation,
    }
    task = await here.api.post("/api/tasks", {key: value for key, value in asked.items() if value})
    text = f"opened {line(task)}"
    if task.get("asked_in"):
        text += "\nIts result comes back here by itself; do not wait or ask for it."
    return Reply(text, task)


async def list_(
    here: Here,
    state: str = "",
    bot: str = "",
    project: str = "",
    query: str = "",
    limit: int = 30,
) -> Reply:
    page = await here.api.get(
        "/api/tasks", state=state, bot_id=bot, project_id=project, q=query, limit=limit
    )
    shown = [line(task) for task in page["items"]]
    if page.get("next_cursor"):
        shown.append(f"(the latest {limit}; narrow it with --query, --state or --bot)")
    return Reply(lines(shown, none="no tasks"), page["items"])


async def show(here: Here, id: str, steps: int = STEPS) -> Reply:
    task = await here.api.get(f"/api/tasks/{part(id)}")
    said = [line(task), "", "asked:", task["goal"]]
    if task["workers"]:
        said += ["", "Workers:"]
        said += [f"  {w['id']}  {w['status']}  {w['title']}" for w in task["workers"]]
    if task["outputs"]:
        said += ["", "outputs:"]
        said += [f"  {o['id']}  v{o['version']}  {o['title']}" for o in task["outputs"]]
    entries: list[dict[str, Any]] = []
    if steps and task["state"] != "done":
        page = await here.api.get(f"/api/sessions/{part(id)}/entries", limit=steps)
        entries = page["items"]
        said += ["", "last steps:", *filter(None, map(entry_line, entries))]
    elif task.get("result"):
        said += ["", "result:", task["result"]]
    return Reply("\n".join(said), {**task, "entries": entries})


async def send(here: Here, id: str, text: str) -> Reply:
    await here.api.get(f"/api/tasks/{part(id)}")
    sent = await here.api.post(f"/api/sessions/{part(id)}/messages", {"text": text})
    said = [f"sent to {id}"]
    for ask in (await here.api.get("/api/asks", state="open", session_id=id))["items"]:
        said += [
            f"It still waits for the owner's answer to {ask['id']}, which this is not. Once they "
            f"told you, give it with `prakta ask answer {ask['id']}`:",
            f"  {ask.get('question') or ask.get('title') or ''}",
            *options(ask),
        ]
    return Reply("\n".join(said), sent)


async def stop(here: Here, id: str) -> Reply:
    task = await here.api.get(f"/api/tasks/{part(id)}")
    where = f"/api/sessions/{part(id)}"
    at_work = [w for w in task["workers"] if w["status"] in ("running", "waiting")]
    for worker in at_work:
        await here.api.post(f"/api/sessions/{part(worker['id'])}/stop")
    # Last, since a Worker that stops reports to the Bot, which would go on.
    try:
        await here.api.post(f"{where}/stop")
    except ApiError as exc:
        if exc.code != "not_running" or not at_work:
            raise
    ids = "".join(f", and its Worker {worker['id']}" for worker in at_work)
    return Reply(f"stopped {id}{ids}; a message to it goes on with it", await here.api.get(where))


async def update(here: Here, id: str, title: str = "") -> Reply:
    if not title:
        raise CommandError("give --title")
    task = await here.api.patch(f"/api/tasks/{part(id)}", {"title": title})
    return Reply(line(task), task)


def line(task: dict[str, Any]) -> str:
    return f"{task['id']}  {task['state']}  {task['bot_id']}  {task['title']}"


START = Command(
    "task",
    "start",
    "open a task and set a Bot to work on it",
    start,
    (
        Param("title", "A few words naming the work, in the owner's language.", required=True),
        Param(
            "prompt",
            "The work, complete on its own: what is wanted in the owner's words, what is known "
            "already, and when it counts as done.",
            required=True,
            from_file=True,
        ),
        Param("project", "The project it is about.", shown="PROJECT"),
        Param("bot", "The Bot to do it; without it, the one asking."),
    ),
)
SHOW = Command(
    "task",
    "show",
    "what was asked, how far it is, its Workers and outputs, its result",
    show,
    (TASK, Param("steps", f"How many of the last steps while it runs ({STEPS}).", int, shown="N")),
)
SEND = Command("task", "send", "say something more in a task", send, (TASK, TEXT))
STOP = Command("task", "stop", "stop a task and its Workers", stop, (TASK,))

TASKS = Noun(
    "task",
    "one piece of work, with a conversation of its own",
    (
        Command(
            "task",
            "list",
            "the latest started first",
            list_,
            (
                Param("state", "Only those.", choices=STATES),
                Param("bot", "Only this Bot's."),
                Param("project", "Only about this project."),
                Param("query", "Words in the title or in what was asked."),
                Param("limit", "How many (30).", int, shown="N"),
            ),
        ),
        SHOW,
        START,
        SEND,
        STOP,
        Command(
            "task",
            "update",
            "rename a task",
            update,
            (TASK, Param("title", "Its new name.")),
        ),
    ),
)
