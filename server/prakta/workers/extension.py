"""The noeta Extension giving agents the worker tools.

``WorkerStart`` returns as soon as the engine is launched; the worker's
final report (or a question it needs answered) arrives later in the same
conversation as a new message (``routing.deliver_report``).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, ClassVar

from noeta import Extension, TaskView, ToolContext, ToolOutput, text_output

from prakta.machines import MachineError
from prakta.projects import ProjectError

from .store import LIVE_STATES

if TYPE_CHECKING:
    from .facade import Workers

EXTENSION_NAME = "prakta_workers"
#: Events WorkerRead returns by default.
READ_LIMIT = 30
#: Why an action waits for (or is refused without) the owner in a conversation with outsiders.
OUTSIDERS = "this conversation carries other people's words, and {what} uses your owner's own reach"


class WorkersExtension(Extension):
    name = EXTENSION_NAME

    def __init__(self, workers: Workers) -> None:
        self._tools = (
            _WorkerStart(workers),
            _WorkerTell(workers),
            _WorkerList(workers),
            _ProjectList(workers),
            _ProjectAdd(workers),
            _WorkerRead(workers),
            _WorkerMerge(workers),
        )

    def tools(self, view: TaskView) -> list[Any]:
        return list(self._tools)


class _WorkerTool:
    read_only = False
    clearable = False
    name = ""
    description = ""
    input_schema: ClassVar[dict[str, Any]] = {}

    def __init__(self, workers: Workers) -> None:
        self._workers = workers

    async def conversation(self, ctx: ToolContext) -> dict[str, Any]:
        # A sub-agent's own task is no conversation's: it works for its root's.
        return await self._workers.routing.conversation(ctx.root_id or ctx.task_id)

    def outsider(self, ctx: ToolContext) -> bool:
        return self._workers.routing.is_outsider(ctx)


class _WorkerStart(_WorkerTool):
    name = "WorkerStart"
    summary = (
        "Start a coding worker on a project (ProjectList gives the ids). "
        "First decide whether you need a worker at all: for a question you can answer by "
        "reading the files yourself (explain architecture, locate code, summarize a module), "
        "use your own shell/read tools on the project path from ProjectList and answer here — "
        "do not start a worker or a branch for that. Start a worker only for deep multi-file "
        "investigation or work that will change files. A worker works in its own git branch: "
        "a new one unless you name an existing branch or a new name. read_only starts a review "
        "that cannot change files; with in_place it runs in the project's main checkout without "
        "creating a branch (read_only required; use it for read-only work on the owner's current "
        "checkout). Returns the session id at once; the worker's report arrives in this "
        "conversation as a message when it is done, and so does any question it needs answered. "
        "In a conversation with other people, a start that may change files waits for your "
        "owner's approval."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "worker": {"type": "string", "description": "Worker name."},
            "project": {"type": "string", "description": "Project id."},
            "prompt": {"type": "string", "description": "The task, self-contained."},
            "branch": {
                "type": "string",
                "description": "The branch to work in; created from base when it does not exist.",
            },
            "base": {"type": "string", "description": "Base of a new branch."},
            "title": {"type": "string", "description": "A short title for the session."},
            "model": {"type": "string"},
            "effort": {"type": "string"},
            "read_only": {"type": "boolean"},
            "in_place": {
                "type": "boolean",
                "description": (
                    "Read-only run in the project's main checkout; no branch or worktree."
                ),
            },
        },
        "required": ["worker", "project", "prompt"],
    }

    @property
    def description(self) -> str:  # type: ignore[override]
        names = self._workers.worker_names()
        return f"{self.summary} Workers: {', '.join(names)}." if names else self.summary

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        read_only = bool(input.get("read_only"))
        try:
            conversation = await self.conversation(ctx)
            request: dict[str, Any] = {
                "project_id": str(input["project"]),
                "prompt": str(input["prompt"]),
                "branch": str(input.get("branch") or ""),
                "base": input.get("base") or None,
                "title": str(input.get("title") or ""),
                "model": str(input.get("model") or ""),
                "effort": input.get("effort") or None,
                "in_place": bool(input.get("in_place")),
                "started_by": {
                    "kind": "agent",
                    "id": conversation["agent_id"],
                    "task_id": ctx.task_id,
                    "call_id": ctx.call_id,
                    "text": str(input["prompt"]),
                },
                "conversation_id": conversation["id"],
            }
            if self.outsider(ctx):
                await self._workers.request_start(
                    str(input["worker"]),
                    **request,
                    read_only=read_only,
                    task_id=ctx.task_id,
                    root_task_id=ctx.root_id or ctx.task_id,
                )
                return text_output(
                    f"Not started yet: {OUTSIDERS.format(what='a worker')}, so your owner "
                    "approves it first. The request is on their list; whether it started (and "
                    "later the worker's report) arrives here as a message. Carry on meanwhile "
                    "(in a chat, say it waits for your owner's approval) and don't ask again."
                )
            session_id = await self._workers.start(
                str(input["worker"]), read_only=read_only, **request
            )
        except (LookupError, ValueError, RuntimeError, OSError, ProjectError, MachineError) as exc:
            return text_output(f"Not started: {exc}", is_error=True)
        session = await self._workers.get_session(session_id)
        return text_output(
            f"Started worker session {session_id} on branch {session['branch']}. Its report will "
            "arrive here as a message; use WorkerTell to add instructions meanwhile."
        )


class _WorkerTell(_WorkerTool):
    name = "WorkerTell"
    description = (
        "Send a message to a worker session you started. While the worker waits on a question "
        "or a permission, the message answers it (an option label, or allow / deny); otherwise "
        "it is new input: mid-turn it steers the running work, after the worker finished it "
        "continues the same session."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "session": {"type": "string", "description": "The worker session id."},
            "text": {"type": "string"},
        },
        "required": ["session", "text"],
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        session_id, text = str(input["session"]), str(input["text"])
        try:
            session = await self._workers.get_session(session_id)
            conversation = await self.conversation(ctx)
            if session["conversation_id"] != conversation["id"]:
                return text_output(
                    "Not sent: this worker session was not started from this conversation.",
                    is_error=True,
                )
            asks = [
                a for a in session["open_asks"] if self._workers.ask_audience(session, a) == "agent"
            ]
            if asks:
                await self._workers.answer(session_id, str(asks[0]["ask_id"]), text)
                return text_output(f"Answered the worker's open question in {session_id}.")
            outsider = self.outsider(ctx)
            try:
                if outsider and session["state"] not in LIVE_STATES:
                    raise ValueError(session_id)
                await self._workers.send(session_id, text, live_only=outsider)
            except ValueError:
                if not outsider:
                    raise
                return text_output(
                    f"Not sent: {session_id} has finished, and continuing it is new work: "
                    f"{OUTSIDERS.format(what='a worker')}. Start a new one with WorkerStart; "
                    "your owner approves it.",
                    is_error=True,
                )
        except (KeyError, LookupError, ValueError, RuntimeError) as exc:
            return text_output(f"Not sent: {exc}", is_error=True)
        if session["open_asks"]:
            return text_output(
                f"Sent to worker session {session_id}. Its permission prompt waits for your "
                "owner: in a conversation with other people only they answer those."
            )
        return text_output(f"Sent to worker session {session_id}.")


class _WorkerList(_WorkerTool):
    name = "WorkerList"
    read_only = True
    description = "List the worker sessions started from this conversation with their state."
    input_schema: ClassVar[dict[str, Any]] = {"type": "object", "properties": {}}

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        conversation = await self.conversation(ctx)
        sessions = await self._workers.list_sessions(conversation_id=conversation["id"])
        rows = [
            {
                "session": s["id"],
                "worker": s["worker"],
                "project": s["project_id"],
                "branch": s["branch"],
                "title": s["title"],
                "state": s["state"],
                "waiting_on": [a.get("title") for a in s["open_asks"]],
            }
            for s in sessions
        ]
        return text_output(json.dumps(rows, ensure_ascii=False) if rows else "No worker sessions.")


class _ProjectList(_WorkerTool):
    name = "ProjectList"
    read_only = True
    description = (
        "List the projects workers can start in (the id WorkerStart takes) with their "
        "branches and where each is checked out. With scan, list instead the git repositories "
        "on a machine that are not projects yet (its home searched, hidden dirs and "
        "node_modules skipped), most recently committed first, for ProjectAdd."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "scan": {"type": "boolean"},
            "machine": {
                "type": "string",
                "description": "Machine id or name to scan; default the main machine.",
            },
        },
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        projects = self._workers.projects
        if input.get("scan"):
            try:
                machine_id = await _machine_id(self._workers, str(input.get("machine") or ""))
                found = await projects.scan_candidates(machine_id)
            except (LookupError, RuntimeError, ProjectError, MachineError) as exc:
                return text_output(f"Not scanned: {exc}", is_error=True)
            found.sort(key=lambda r: str(r.get("last_commit_at") or ""), reverse=True)
            return text_output(
                json.dumps(found, ensure_ascii=False) if found else "No git repositories found."
            )
        rows = []
        for project in await projects.list_projects():
            branches = await projects.list_branches(str(project["id"]))
            rows.append(
                {
                    "project": project["id"],
                    "path": project.get("path"),
                    "machine": project.get("machine_name") or project.get("machine_id"),
                    "default_branch": project.get("default_branch"),
                    "branches": [b["name"] for b in branches],
                }
            )
        return text_output(json.dumps(rows, ensure_ascii=False) if rows else "No projects yet.")


class _ProjectAdd(_WorkerTool):
    name = "ProjectAdd"
    description = (
        "Add a project (a git repository on a machine) so workers can start in it. Give path "
        "for an existing checkout (used in place), remote_url to clone a repository into the "
        "machine's new-projects dir, or only name to create a new empty repository there. "
        "ProjectList with scan finds existing repositories."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "An existing git checkout (~ allowed)."},
            "remote_url": {"type": "string", "description": "A git URL to clone."},
            "name": {
                "type": "string",
                "description": "Project name; given alone, the name of a new empty repository.",
            },
            "machine": {
                "type": "string",
                "description": "Machine id or name; default the main machine.",
            },
        },
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        path = str(input.get("path") or "").strip()
        remote_url = str(input.get("remote_url") or "").strip()
        name = str(input.get("name") or "").strip()
        if self.outsider(ctx):
            return text_output(
                f"Not added: {OUTSIDERS.format(what='adding a project')}. Projects are added only "
                "in your owner's own conversations; ask them to add it from the web or their DM "
                "with you.",
                is_error=True,
            )
        if not (path or remote_url or name):
            return text_output("Not added: give a path, a remote_url or a name.", is_error=True)
        if remote_url:
            spec: dict[str, Any] = {"mode": "clone", "remote_url": remote_url, "path": path}
        elif path:
            spec = {"mode": "path", "path": path}
        else:
            spec = {"mode": "new"}
        spec["name"] = name
        try:
            spec["machine_id"] = await _machine_id(self._workers, str(input.get("machine") or ""))
            project = await self._workers.projects.create_project(spec)
        except (LookupError, RuntimeError, ProjectError, MachineError) as exc:
            return text_output(f"Not added: {exc}", is_error=True)
        where = project.get("machine_name") or project.get("machine_id")
        return text_output(
            f"Added project {project['id']} at {project['path']} on {where} "
            f"(default branch {project['default_branch']})."
        )


async def _machine_id(workers: Workers, wanted: str) -> str | None:
    """The machine named by id or name; None (the main machine) when not given."""
    if not wanted:
        return None
    for machine in await workers.machines.list_machines():
        if wanted in (machine["id"], machine["name"]):
            return str(machine["id"])
    raise LookupError(f"no machine {wanted!r}")


class _WorkerRead(_WorkerTool):
    name = "WorkerRead"
    read_only = True
    description = (
        "Read a worker session's recent events (what it said, tools it ran, questions, its end) "
        "after an optional seq."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "session": {"type": "string"},
            "after_seq": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        "required": ["session"],
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        try:
            session = await self._workers.get_session(str(input["session"]))
            events = await self._workers.events(session["id"], int(input.get("after_seq") or 0))
        except KeyError as exc:
            return text_output(f"Not found: {exc}", is_error=True)
        limit = int(input.get("limit") or READ_LIMIT)
        lines = [f"{session['id']} ({session['worker']}, {session['branch']}): {session['state']}"]
        for record in events[-limit:]:
            lines.append(f"#{record['seq']} {_summary(record['event'])}")
        return text_output("\n".join(lines))


class _WorkerMerge(_WorkerTool):
    name = "WorkerMerge"
    description = (
        "Merge the branch of a worker session you started into its base branch once its work "
        "is done: through its pull request when the project is on GitHub, else locally. The "
        "worktree and branch are removed afterwards, unless the branch was already checked out "
        "in a worktree of its own before. On conflicts nothing is merged and the "
        "conflicting files are listed. In a conversation with other people the merge waits "
        "for approval first."
    )
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "session": {"type": "string", "description": "The worker session id."},
            "method": {"type": "string", "enum": ["squash", "merge", "rebase"]},
        },
        "required": ["session"],
    }

    async def run(self, input: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        session_id = str(input["session"])
        try:
            session = await self._workers.get_session(session_id)
            conversation = await self.conversation(ctx)
            if session["conversation_id"] != conversation["id"]:
                return text_output(
                    "Not merged: this worker session was not started from this conversation.",
                    is_error=True,
                )
            method = str(input.get("method") or "squash")
            if self.outsider(ctx):
                await self._workers.request_merge(
                    session_id,
                    method=method,
                    task_id=ctx.task_id,
                    root_task_id=ctx.root_id or ctx.task_id,
                )
                return text_output(
                    f"Not merged yet: {OUTSIDERS.format(what='merging')}, so your owner approves "
                    "it first. The request is on their list; the merge result (or its conflicts) "
                    "arrives here as a message. Carry on meanwhile and don't ask again."
                )
            result = await self._workers.merge_branch(
                str(session["branch_id"]), method=method, session_id=session_id
            )
        except (KeyError, LookupError, ValueError, RuntimeError, ProjectError) as exc:
            return text_output(f"Not merged: {exc}", is_error=True)
        if not result.get("merged"):
            conflicts = ", ".join(str(c) for c in result.get("conflicts") or [])
            return text_output(
                f"Not merged: branch {session['branch']} conflicts with its base in {conflicts}.",
                is_error=True,
            )
        return text_output(
            f"Merged branch {session['branch']} ({result.get('via')}, {result.get('commit')})."
        )


def _summary(event: dict[str, Any]) -> str:
    kind = event.get("type")
    if kind in ("said", "thought"):
        return f"{kind}: {event.get('text', '')[:1000]}"
    if kind == "tool":
        if event.get("phase") == "start":
            arg = json.dumps(event.get("arg") or {}, ensure_ascii=False)[:300]
            return f"tool {event.get('name')} {arg}"
        status = "error" if event.get("is_error") else "ok"
        return f"tool {event.get('name')} -> {status}: {str(event.get('result', ''))[:300]}"
    if kind == "asked":
        return f"asked ({event.get('kind')}): {event.get('title', '')}"
    if kind == "usage":
        return f"usage in={event.get('input_tokens', 0)} out={event.get('output_tokens', 0)}"
    if kind == "ended":
        if event.get("failure"):
            return f"ended {event['failure']}: {event.get('message', '')[:500]}"
        return f"ended: {event.get('final_text', '')[:1000]}"
    return json.dumps(event, ensure_ascii=False)[:300]
