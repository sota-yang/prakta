"""Control-plane verbs for projects, workers and schedules.

All verbs read through the running server's API with the owner token, like
``prakta conversations``. Reads are safe to run anywhere the owner token is
readable; mutating verbs are the owner's direct control plane (the same reach
as the web UI). Agent-facing approval gates for outsider conversations live in
the server facades, not here.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from typing import Any

from prakta.config import CONVERSATION_ENV
from prakta_sdk import EFFORTS

from . import workspace_cli
from .conversation_cli import Client, CliError

TYPE_LABEL = {
    "said": "说",
    "thought": "想",
    "tool": "工具",
    "asked": "问",
    "usage": "用量",
    "ended": "结束",
}

MERGE_METHODS = ("squash", "merge", "rebase")
WAIT_STATES = frozenset({"done", "failed", "cancelled", "canceled", "interrupted", "waiting"})


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    worker = commands.add_parser("worker", help="start/read/steer/stop coding workers")
    worker_sub = worker.add_subparsers(dest="worker_command", required=True)

    wl = worker_sub.add_parser("list", help="list worker sessions")
    wl.add_argument("--state")
    wl.add_argument("--project")
    wl.add_argument("--limit", type=int, default=30)
    wl.add_argument("--json", action="store_true", help="print raw JSON")

    wr = worker_sub.add_parser("read", help="read one worker session's event stream")
    wr.add_argument("session")
    wr.add_argument("--after", type=int, default=0, help="events after this seq")
    wr.add_argument("--limit", type=int, default=50)
    wr.add_argument("--json", action="store_true", help="print raw JSON")

    ww = worker_sub.add_parser("wait", help="wait for a terminal state or an open question")
    ww.add_argument("session")
    ww.add_argument("--timeout", type=float, default=600.0, help="maximum seconds to wait")
    ww.add_argument("--interval", type=float, default=2.0, help="seconds between session reads")
    ww.add_argument("--json", action="store_true", help="print the collected result as JSON")

    wc = worker_sub.add_parser("collect", help="collect the complete result and open asks")
    wc.add_argument("session")
    wc.add_argument("--json", action="store_true", help="print raw result JSON")

    ws = worker_sub.add_parser("start", help="start a worker in a project branch")
    ws.add_argument("--project", required=True, help="project id (prakta project list)")
    ws.add_argument("--prompt", required=True, help="self-contained task for the worker")
    ws.add_argument("--title", default="", help="a few words naming the work, for the owner's list")
    ws.add_argument("--worker", help="worker/plugin id; defaults to the configured coder")
    target = ws.add_mutually_exclusive_group()
    target.add_argument("--branch", help="attach to this existing branch/worktree")
    target.add_argument("--new-branch", dest="new_branch", help="create this named branch first")
    target.add_argument(
        "--in-place", action="store_true", help="read-only run in the main checkout"
    )
    ws.add_argument("--read-only", action="store_true", help="review only; the engine cannot edit")
    ws.add_argument("--model", default="", help="model id; defaults to the worker's model")
    ws.add_argument("--effort", choices=EFFORTS, help="reasoning effort")
    ws.add_argument(
        "--conversation",
        help=(
            "conversation that receives the worker's report; defaults to "
            f"${CONVERSATION_ENV} when set"
        ),
    )
    ws.add_argument("--json", action="store_true", help="print the created session as JSON")

    wt = worker_sub.add_parser("tell", help="steer a running worker or continue a finished one")
    wt.add_argument("session")
    wt.add_argument("--text", required=True)
    wt.add_argument("--json", action="store_true")

    wa = worker_sub.add_parser("answer", help="answer a worker's blocking question/permission ask")
    wa.add_argument("session")
    wa.add_argument("--ask", help="ask id; defaults to the session's single open ask")
    answer = wa.add_mutually_exclusive_group(required=True)
    answer.add_argument("--text", help="answer text (or the option label)")
    answer.add_argument(
        "--option-index",
        type=int,
        help="option index as printed by read/wait/collect, e.g. [0] for the first",
    )
    wa.add_argument("--json", action="store_true")

    wp = worker_sub.add_parser("stop", help="stop a running worker")
    wp.add_argument("session")
    wp.add_argument("--json", action="store_true")

    wm = worker_sub.add_parser("merge", help="merge a finished worker's branch")
    wm.add_argument("session")
    wm.add_argument("--method", choices=MERGE_METHODS, default="squash")
    wm.add_argument("--json", action="store_true")

    project = commands.add_parser("project", help="list/add/scan projects")
    project_sub = project.add_subparsers(dest="project_command", required=True)
    pl = project_sub.add_parser("list", help="list projects")
    pl.add_argument("--json", action="store_true", help="print raw JSON")

    pa = project_sub.add_parser("add", help="add a git checkout, clone URL or new repo")
    pa.add_argument("--path", help="existing checkout path (~ allowed)")
    pa.add_argument("--remote-url", dest="remote_url", help="git URL to clone")
    pa.add_argument("--name", help="project name (alone: create an empty repo)")
    pa.add_argument("--machine", help="machine id or name; defaults to the main machine")
    pa.add_argument("--json", action="store_true")

    ps = project_sub.add_parser("scan", help="scan a machine for git repos not added yet")
    ps.add_argument("--machine", help="machine id or name; defaults to the main machine")
    ps.add_argument("--root", help="root directory to scan")
    ps.add_argument("--json", action="store_true")


def run(args: argparse.Namespace) -> None:
    try:
        if args.command == "worker":
            _run_worker(args)
        elif args.command == "project":
            _run_project(args)
        else:  # pragma: no cover - argparse enforces
            raise CliError("unknown control command")
    except CliError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def _client() -> Client:
    return Client.from_env()


def _emit(value: Any, as_json: bool, render: Any) -> None:
    if as_json:
        print(json.dumps(value, ensure_ascii=False, indent=2))
    else:
        render(value)


# ---------------------------------------------------------------- worker


def _run_worker(args: argparse.Namespace) -> None:
    if args.worker_command == "list":
        _worker_list(args)
    elif args.worker_command == "read":
        _worker_read(args)
    elif args.worker_command == "wait":
        _worker_wait(args)
    elif args.worker_command == "collect":
        _worker_collect(args)
    elif args.worker_command == "start":
        _worker_start(args)
    elif args.worker_command == "tell":
        _worker_tell(args)
    elif args.worker_command == "answer":
        _worker_answer(args)
    elif args.worker_command == "stop":
        _worker_stop(args)
    elif args.worker_command == "merge":
        _worker_merge(args)
    else:  # pragma: no cover
        raise CliError("unknown worker command")


def _worker_list(args: argparse.Namespace) -> None:
    params: dict[str, Any] = {"kind": "worker", "include_old": "true"}
    if args.state:
        params["state"] = args.state
    if getattr(args, "project", None):
        params["project_id"] = args.project
    items = _client().get("/api/sessions", **params)["items"]
    items = items[: args.limit]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for s in items:
        title = s.get("title") or s.get("branch") or s["id"]
        print(f"{s['id']}  {s.get('status', ''):<8} {s.get('worker', ''):<11} {title}")


def _worker_event_records(client: Client, session_id: str) -> list[dict[str, Any]]:
    return client.get(f"/api/sessions/{session_id}/worker-events")["items"]


def _worker_read(args: argparse.Namespace) -> None:
    client = _client()
    session = client.get(f"/api/sessions/{args.session}")
    records = _worker_event_records(client, args.session)
    records = [r for r in records if int(r.get("seq", 0)) > args.after]
    records = records[-args.limit :] if args.limit else records
    if args.json:
        print(json.dumps({"session": session, "events": records}, ensure_ascii=False, indent=2))
        return
    title = session.get("title") or session.get("branch") or args.session
    print(f"# {title} — {session.get('status', '')}")
    for record in records:
        event = record.get("event") or {}
        kind = str(event.get("type") or "")
        label = TYPE_LABEL.get(kind, kind or "event")
        text = _event_text(event)
        seq = record.get("seq")
        print(f"{seq:>4} {label} {text}".rstrip())


def _require_worker(session: dict[str, Any], session_id: str) -> None:
    if session.get("kind") != "worker":
        raise CliError(f"{session_id} is not a worker session")


def _collect_result(
    client: Client,
    session: dict[str, Any],
    records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    session_id = str(session["id"])
    _require_worker(session, session_id)
    if records is None:
        records = _worker_event_records(client, session_id)
    ended = next(
        (
            event
            for record in reversed(records)
            if isinstance((event := record.get("event") or {}), dict)
            and event.get("type") == "ended"
        ),
        None,
    )
    final_text = ""
    failure = session.get("failure")
    failure_message = session.get("message") or ""
    if ended is not None:
        final_text = str(ended.get("final_text") or "")
        failure = ended.get("failure")
        failure_message = str(ended.get("message") or failure_message or "")
    final_text = final_text or str(session.get("final_text") or "")

    asks = client.get("/api/asks", state="open", session_id=session_id)["items"]
    if session.get("status") == "waiting" and not asks:
        asks = _asked_events(records)
    return {
        "id": session_id,
        "status": session.get("status") or "",
        "title": session.get("title") or "",
        "branch": session.get("branch") or (session.get("place") or {}).get("branch"),
        "head_sha": _branch_head(client, session),
        "conversation_id": session.get("parent_session_id"),
        "final_text": final_text,
        "failure": failure,
        "failure_message": failure_message,
        "open_asks": asks,
    }


def _asked_events(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Asks in the current run stretch, de-duplicated by engine ask id.
    The asks API is the source for owner asks; this fallback also preserves
    question details on servers whose session has no corresponding owner row."""
    asked: dict[str, dict[str, Any]] = {}
    for record in records:
        event = record.get("event") or {}
        if not isinstance(event, dict):
            continue
        if event.get("type") == "ended":
            asked.clear()
        elif event.get("type") == "asked":
            key = str(event.get("ask_id") or record.get("seq") or len(asked))
            asked[key] = event
    return list(asked.values())


def _branch_head(client: Client, session: dict[str, Any]) -> str | None:
    for key in ("head_sha", "head"):
        value = session.get(key)
        if isinstance(value, str) and value:
            return value
    project_id = session.get("project_id") or (session.get("place") or {}).get("project_id")
    branch = session.get("branch") or (session.get("place") or {}).get("branch")
    if not project_id or not branch:
        return None
    # Branch listing reads stored facts. Do not call /diff here: it runs git.
    try:
        branches = client.get(f"/api/projects/{project_id}/branches")["items"]
    except CliError:
        return None
    for item in branches:
        if item.get("name") == branch or item.get("id") == session.get("branch_id"):
            head = item.get("head_sha")
            return str(head) if head else None
    return None


def _worker_collect(args: argparse.Namespace) -> None:
    client = _client()
    session = client.get(f"/api/sessions/{args.session}")
    result = _collect_result(client, session)
    _emit(result, args.json, _render_collected)


def _worker_wait(args: argparse.Namespace) -> None:
    timeout = args.timeout
    interval = args.interval
    if not math.isfinite(timeout) or timeout < 0:
        raise CliError("--timeout must be a finite number of seconds >= 0")
    if not math.isfinite(interval) or interval <= 0:
        raise CliError("--interval must be a finite number of seconds > 0")
    client = _client()
    session_id = args.session
    deadline = time.monotonic() + timeout
    session = client.get(f"/api/sessions/{session_id}")
    while True:
        _require_worker(session, session_id)
        status = str(session.get("status") or "")
        if status in WAIT_STATES:
            result = _collect_result(client, session)
            _emit(result, args.json, _render_collected)
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CliError(
                f"timed out after {timeout:g}s waiting for {session_id}; the worker may still "
                f"be running (last status {status or 'unknown'}); check it with "
                f"`prakta worker collect {session_id}`"
            )
        time.sleep(min(interval, remaining))
        session = client.get(f"/api/sessions/{session_id}")


def _render_collected(result: dict[str, Any]) -> None:
    title = result.get("title") or result["id"]
    print(f"# {title} — {result.get('status', '')}")
    branch = result.get("branch")
    if branch:
        head = result.get("head_sha")
        print(f"branch: {branch}" + (f" ({head[:12]})" if head else ""))
    if result.get("conversation_id"):
        print(f"conversation: {result['conversation_id']}")
    if result.get("failure"):
        detail = result.get("failure_message") or ""
        print(f"failure: {result['failure']}" + (f" — {detail}" if detail else ""))
    asks = result.get("open_asks") or []
    if asks:
        print("open asks:")
        for ask in asks:
            ask_id = ask.get("id") or ask.get("ask_id")
            print(f"ask {ask_id}:" if ask_id else "ask:")
            print(_collect_ask_text(ask))
    final = result.get("final_text") or ""
    if final:
        print(final)
    elif not result.get("failure") and not asks:
        print("(no final answer yet)")


def _collect_ask_text(ask: dict[str, Any]) -> str:
    if isinstance(ask.get("questions"), list):
        return _asked_event_text(ask)
    return _asked_event_text(
        {
            "title": ask.get("title") or "",
            "questions": [
                {"question": ask.get("question") or "", "options": ask.get("options") or []}
            ],
        }
    )


def _resolve_worker(client: Client, wanted: str | None) -> str:
    """Pick the worker id: explicit flag, the general default, else the first
    that is installed and logged in on some machine, else the first there is
    (the web shell uses the same fallback)."""
    if wanted:
        return wanted
    general = client.get("/api/settings/general")
    default_coder = general.get("default_coder") if isinstance(general, dict) else ""
    if isinstance(default_coder, str) and default_coder:
        return default_coder
    workers = client.get("/api/workers")
    items = workers.get("items") if isinstance(workers, dict) else workers
    ids = [str(w["id"]) for w in items or [] if isinstance(w, dict) and w.get("id")]
    machines = client.get("/api/machines")
    ready = {
        install.get("worker_id")
        for machine in (machines.get("items") if isinstance(machines, dict) else None) or []
        for install in machine.get("workers") or []
        if install.get("state") == "installed" and install.get("logged_in") is not False
    }
    for worker_id in [i for i in ids if i in ready] or ids:
        return worker_id
    raise CliError("no worker available: set a default coder in settings or pass --worker")


def _worker_start(args: argparse.Namespace) -> None:
    in_place = bool(args.in_place)
    conversation = getattr(args, "conversation", None)
    if conversation is None:
        conversation = os.environ.get(CONVERSATION_ENV, "").strip()
    else:
        conversation = conversation.strip()
        if not conversation:
            raise CliError("--conversation must not be empty")
    branch: dict[str, Any]
    if args.branch:
        branch = {"mode": "existing", "name": args.branch}
    elif args.new_branch:
        branch = {"mode": "new", "name": args.new_branch}
    else:
        branch = {"mode": "new", "name": None}
    client = _client()
    body: dict[str, Any] = {
        "kind": "worker",
        "worker": _resolve_worker(client, args.worker),
        "prompt": args.prompt,
        "project_id": args.project,
        "branch": branch,
        "read_only": bool(args.read_only or in_place),
        "in_place": in_place,
    }
    if conversation:
        body["conversation_id"] = conversation
    if args.title.strip():
        body["title"] = args.title.strip()
    if args.model:
        body["model"] = args.model
    if args.effort:
        body["effort"] = args.effort
    session = client.post("/api/sessions", body)
    if args.json:
        print(json.dumps(session, ensure_ascii=False, indent=2))
        return
    branch = (session.get("place") or {}).get("branch") or session.get("branch")
    print(f"started {session.get('id')} on {branch} ({session.get('status', '')})")


def _worker_tell(args: argparse.Namespace) -> None:
    result = _client().post(f"/api/sessions/{args.session}/messages", {"text": args.text})
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"sent to {args.session}")


def _worker_answer(args: argparse.Namespace) -> None:
    if args.option_index is None and not (args.text or "").strip():
        raise CliError("give --text or --option-index")
    client = _client()
    session = client.get(f"/api/sessions/{args.session}")
    if session.get("kind") != "worker":
        raise CliError(f"{args.session} is not a worker session")
    ask_id = args.ask
    if not ask_id:
        asks = client.get("/api/asks", state="open", session_id=args.session)["items"]
        if not asks:
            raise CliError(f"{args.session} has no open question/permission to answer")
        if len(asks) > 1:
            ids = ", ".join(str(a.get("id")) for a in asks)
            raise CliError(f"{args.session} has {len(asks)} open asks; pass --ask: {ids}")
        ask_id = str(asks[0]["id"])
    body: dict[str, Any] = {}
    if args.text is not None:
        body["text"] = args.text
    if args.option_index is not None:
        body["option_index"] = args.option_index
    result = client.post(f"/api/asks/{ask_id}/answer", body)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"answered {ask_id} for {args.session}")


def _worker_stop(args: argparse.Namespace) -> None:
    session = _client().post(f"/api/sessions/{args.session}/stop")
    _emit(
        session,
        args.json,
        lambda s: print(f"stopped {s.get('id')} ({s.get('status', '')})"),
    )


def _worker_merge(args: argparse.Namespace) -> None:
    client = _client()
    session = client.get(f"/api/sessions/{args.session}")
    project_id = session.get("project_id") or (session.get("place") or {}).get("project_id")
    branch = session.get("branch") or (session.get("place") or {}).get("branch")
    if not project_id or not branch:
        raise CliError(f"{args.session} has no project/branch to merge")
    # Kept as an alias of `prakta workspace merge` for existing callers.
    workspace_cli.merge(
        client,
        project_id,
        branch,
        args.method,
        args.json,
        timed_out=(
            f"merge for {args.session} on branch {branch} timed out; check the session state "
            "and the branch before deciding whether to retry"
        ),
    )


# ---------------------------------------------------------------- project


def _run_project(args: argparse.Namespace) -> None:
    if args.project_command == "list":
        _project_list(args)
    elif args.project_command == "add":
        _project_add(args)
    elif args.project_command == "scan":
        _project_scan(args)
    else:  # pragma: no cover
        raise CliError("unknown project command")


def _project_list(args: argparse.Namespace) -> None:
    items = _client().get("/api/projects")["items"]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for p in items:
        print(f"{p['id']}  {p.get('path') or p.get('remote_url') or ''}")


def _resolve_machine(client: Client, wanted: str | None) -> str | None:
    if not wanted:
        return None
    machines = client.get("/api/machines")
    items = machines.get("items") if isinstance(machines, dict) else machines
    for machine in items or []:
        if wanted in (machine.get("id"), machine.get("name")):
            return str(machine["id"])
    raise CliError(f"no machine {wanted!r}")


def _project_add(args: argparse.Namespace) -> None:
    if not (args.path or args.remote_url or args.name):
        raise CliError("give --path, --remote-url or --name")
    client = _client()
    if args.remote_url:
        spec: dict[str, Any] = {"mode": "clone", "remote_url": args.remote_url}
        if args.path:
            spec["path"] = args.path
    elif args.path:
        spec = {"mode": "path", "path": args.path}
    else:
        spec = {"mode": "new"}
    if args.name:
        spec["name"] = args.name
    machine_id = _resolve_machine(client, args.machine)
    if machine_id:
        spec["machine_id"] = machine_id
    # A clone can run as long as the server's own clone timeout.
    timeout = 1800 if args.remote_url else 60
    project = client.post("/api/projects", spec, timeout=timeout)
    if args.json:
        print(json.dumps(project, ensure_ascii=False, indent=2))
        return
    print(
        f"added project {project['id']} at {project.get('path')} ({project.get('default_branch')})"
    )


def _project_scan(args: argparse.Namespace) -> None:
    client = _client()
    machine_id = _resolve_machine(client, args.machine)
    params: dict[str, Any] = {}
    if machine_id:
        params["machine_id"] = machine_id
    if args.root:
        params["root"] = args.root
    items = client.get("/api/projects/repo-scan", **params)["items"]
    items.sort(key=lambda r: str(r.get("last_commit_at") or ""), reverse=True)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for found in items:
        print(f"{found.get('path')}  {found.get('name') or ''}")


def _event_text(event: dict[str, Any]) -> str:
    kind = event.get("type")
    if kind == "ended":
        return _ended_event_text(event)
    if kind == "asked":
        return _asked_event_text(event)
    for key in ("text", "message", "summary", "title", "name"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(" ".join(value.split()), 200)
    tool = event.get("tool") or event.get("tool_name")
    if tool:
        return _clip(str(tool), 120)
    return ""


def _ended_event_text(event: dict[str, Any]) -> str:
    lines: list[str] = []
    message = event.get("message")
    if isinstance(message, str) and message.strip():
        lines.append(_clip(" ".join(message.split()), 1000))
    elif event.get("failure"):
        lines.append(str(event["failure"]))
    final = event.get("final_text")
    if isinstance(final, str) and final.strip():
        final = final.strip()
        if not lines or final != lines[0]:
            # The final answer is the payload the caller came for: never clip it.
            lines.append(final)
    return "\n".join(lines)


def _asked_event_text(event: dict[str, Any]) -> str:
    lines: list[str] = []
    title = event.get("title")
    if isinstance(title, str) and title.strip():
        lines.append(" ".join(title.split()))
    questions = event.get("questions")
    if isinstance(questions, list):
        for item in questions:
            question: Any
            options: list[Any] = []
            if isinstance(item, str):
                question = item
            elif isinstance(item, dict):
                question = item.get("question") or item.get("header") or ""
                raw_options = item.get("options")
                options = raw_options if isinstance(raw_options, list) else []
            else:
                continue
            if isinstance(question, str) and question.strip():
                question = " ".join(question.split())
                if question not in lines:
                    lines.append(f"问题: {question}")
            # Zero-based, the index `worker answer --option-index` takes.
            for index, option in enumerate(options):
                if isinstance(option, dict):
                    label = option.get("label") or option.get("value") or ""
                    description = option.get("description") or ""
                else:
                    label, description = option, ""
                line = f"  [{index}] {label}"
                if description:
                    line += f" — {description}"
                lines.append(line)
    if not lines:
        for key in ("tool_name", "message", "summary", "name"):
            value = event.get(key)
            if isinstance(value, str) and value.strip():
                lines.append(_clip(" ".join(value.split()), 200))
                break
    return "\n".join(lines)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
