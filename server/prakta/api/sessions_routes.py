"""Sessions: listing, starting, messaging, timelines and the right-pane views."""

# ruff: noqa: RUF001

from __future__ import annotations

import contextlib
import os
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute

import prakta_sdk
from prakta.models import STRENGTHS
from prakta.projects import ProjectError

from . import store, targets, views
from .http import (
    ApiError,
    body,
    created,
    not_found,
    ok,
    path,
    query,
    query_bool,
    query_int,
    route,
    text,
)

if TYPE_CHECKING:
    from .facade import Api

KINDS = ("conversation", "worker")


async def with_models(api: Api, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conversations carry the model and strength their next message runs on:
    picked there, else the Bot's, else the default. The Bot's own choice is
    what its main chat picks."""
    if not any(s["kind"] == "conversation" for s in sessions):
        return sessions
    infos = await views.agent_infos(api)
    defaults = {
        "model": await views.default_model(api),
        "effort": api.models.default_effort,
    }
    for session in sessions:
        if session["kind"] != "conversation":
            continue
        info = infos.get(str(session.get("agent_id") or ""))
        bot = {"model": info.model if info else None, "effort": info.effort if info else None}
        own = bot if session.get("main_chat") else {k: session.get(k) for k in bot}
        session["model_picked"] = any(own.values())
        for key, value in bot.items():
            session[key] = own[key] or value or defaults[key] or None
    return sessions


async def session_view(api: Api, session_id: str) -> dict[str, Any]:
    return (await with_models(api, [await api.sessions.get(session_id)]))[0]


async def worker_branch(api: Api, session_id: str) -> dict[str, Any]:
    """The branch a worker session works in; 404 for a conversation."""
    session = await api.sessions.get(session_id)
    if session["kind"] != "worker" or not session.get("project_id") or not session.get("branch"):
        raise not_found(f"branch of session {session_id!r}")
    if session.get("workspace_gone"):
        raise ProjectError(
            "workspace_gone",
            "这段对话的工作区已经删除或分离，不能再读取文件、改动或合并",
            {"session_id": session_id, "workspace_gone": True},
        )
    branch_id = session.get("branch_id")
    if not branch_id:
        # A NULL branch_id is either an in-place run in the owner checkout or
        # a legacy named-worktree row. The former follows @base; the latter
        # must also match its recorded cwd so a same-name recreation cannot
        # capture it.
        project = await api.projects.get_project(session["project_id"])
        cwd = session.get("cwd") or ""
        base_path = str(project["path"])
        is_base_cwd = bool(cwd) and (
            cwd == base_path or os.path.realpath(cwd) == os.path.realpath(base_path)
        )
        if is_base_cwd:
            branch_id = f"{session['project_id']}/@base"
        else:
            if not cwd:
                raise ProjectError(
                    "workspace_gone",
                    "这段对话没有可核对的工作目录，不能重新绑定到同名分支",
                    {"session_id": session_id, "workspace_gone": True},
                )
            branch_id = f"{session['project_id']}/{session['branch']}"
            branch = await api.projects.branch_view(branch_id)
            worktree = str(branch.get("worktree_path") or "")
            if not worktree or (
                cwd != worktree and os.path.realpath(cwd) != os.path.realpath(worktree)
            ):
                raise ProjectError(
                    "workspace_gone",
                    "这段对话原来的工作区已经删除；同名新分支不是它的工作区",
                    {"session_id": session_id, "workspace_gone": True},
                )
            return branch
    # Base-checkout sessions have no branches row; resolve the synthetic
    # @base view instead of 404ing their diff/panels.
    return await api.projects.branch_view(branch_id)


def entry_page(
    entries: list[dict[str, Any]], *, after: int | None, before: int | None, limit: int
) -> dict[str, Any]:
    """One page of an ascending timeline (cursors are boundary seqs)."""
    if after is not None:
        rest = [e for e in entries if e["seq"] > after]
        page = rest[:limit]
        more_after = len(rest) > len(page)
    elif before is not None:
        older = [e for e in entries if e["seq"] < before]
        page = older[-limit:]
        more_after = bool(page) and entries[-1]["seq"] > page[-1]["seq"]
    else:
        page = entries[-limit:]
        more_after = False
    more_before = bool(page) and entries[0]["seq"] < page[0]["seq"]
    return {
        "items": page,
        "next_cursor": str(page[-1]["seq"]) if more_after else None,
        "prev_cursor": str(page[0]["seq"]) if more_before else None,
    }


def _cursor(request: Request, name: str) -> int | None:
    value = query(request, name)
    if value is None:
        return None
    if not value.isdigit():
        raise ApiError(400, "bad_request", f"{name} is not a cursor this server issued")
    return int(value)


async def timeline(api: Api, session_id: str) -> list[dict[str, Any]]:
    page = await api.sessions.entry_page(session_id, cursor=None, limit=None)
    agents = await views.agent_infos(api)
    workers = await views.worker_names(api)
    icons = await views.worker_icons(api)
    out = []
    for entry in page["items"]:
        entry = {**entry, "session_id": session_id}
        raw_handoff = entry.get("handoff")
        handoff: dict[str, Any] = raw_handoff if isinstance(raw_handoff, dict) else {}
        # Inbox rows name the sender, not the conversation's own agent.
        is_inbox = entry.get("kind") == "handoff" and handoff.get("direction") == "inbox"
        if is_inbox:
            sender = handoff.get("from_agent_id")
            if sender in workers:
                entry["speaker"] = {
                    "kind": "worker",
                    "id": sender,
                    "name": workers[sender],
                    "icon": icons.get(sender, sender),
                }
            elif sender:
                entry["speaker"] = views.author_actor(sender, agents)
            elif handoff.get("from_session_id"):
                with contextlib.suppress(KeyError):
                    source = await api.sessions.get(handoff["from_session_id"])
                    entry["speaker"] = source.get("actor") or entry["speaker"]
        elif entry.get("speaker", {}).get("kind") == "worker":
            speaker_id = entry["speaker"].get("id")
            if speaker_id in workers:
                entry["speaker"] = {
                    **entry["speaker"],
                    "name": workers[speaker_id],
                    "icon": icons.get(speaker_id, entry["speaker"].get("icon") or speaker_id),
                }
        out.append(entry)
    return out


async def sent_entry(api: Api, session_id: str, sent: str, before: set[str]) -> dict[str, Any]:
    """The owner entry a message produced; a provisional one until the
    timeline shows it."""
    entries = await timeline(api, session_id)
    for entry in reversed(entries):
        if entry["id"] in before:
            break
        if entry["speaker"].get("kind") == "owner" and entry.get("text") == sent:
            return entry
    return {
        "id": f"{session_id}#sent-{len(entries) + 1}",
        "seq": (entries[-1]["seq"] + 1) if entries else 1,
        "at": datetime.now(UTC).isoformat(),
        "speaker": dict(views.OWNER_ACTOR),
        "kind": "message",
        "text": sent,
        "session_id": session_id,
    }


def check_model(api: Api, model: str | None) -> str | None:
    if model and model not in {m.id for m in api.models.list_models()}:
        raise ApiError(422, "invalid", f"no model {model!r}")
    return model


def check_effort(effort: str | None, known: tuple[str, ...] = STRENGTHS) -> str | None:
    if effort and effort not in known:
        raise ApiError(422, "invalid", f"effort must be one of {', '.join(known)}")
    return effort


async def start_session(api: Api, data: dict[str, Any]) -> str:
    kind = text(data, "kind", required=True)
    prompt = text(data, "prompt", required=True) or ""
    if kind not in KINDS:
        raise ApiError(400, "bad_request", f"kind must be one of {', '.join(KINDS)}")
    if not prompt.strip():
        raise ApiError(422, "invalid", "prompt must not be empty")
    conversation_id = text(data, "conversation_id")
    if conversation_id is not None:
        conversation_id = conversation_id.strip()
        if not conversation_id:
            raise ApiError(422, "invalid", "conversation_id must not be empty")
        if kind != "worker":
            raise ApiError(422, "invalid", "conversation_id is only valid for worker sessions")
        try:
            conversation = await api.routing.conversation(conversation_id)
        except KeyError:
            raise ApiError(
                422, "invalid", f"conversation {conversation_id!r} does not exist"
            ) from None
        # An outsider conversation's worker starts go through the owner-approval
        # ask (Workers.request_start); naming one here would skip it.
        if conversation["outsider"]:
            raise ApiError(
                422,
                "invalid",
                f"conversation {conversation_id!r} includes people other than the owner; "
                "it cannot receive a worker report started here",
            )
        if conversation["place_kind"] == "owner_dm":
            raise ApiError(
                422,
                "needs_task",
                "work is done in a task of its own: open one with "
                "`prakta task start --title ... --prompt ...` and start the Worker there",
            )
        conversation_id = str(conversation["id"])
    if kind == "conversation":
        if text(data, "model") or text(data, "effort"):
            raise ApiError(
                422, "invalid", "a main chat runs on its Bot's model; only a task has its own"
            )
        agent_id = text(data, "agent_id")
        delivery = await api.routing.owner_message(prompt, agent_id=agent_id)
        return delivery.conversation_id
    worker = text(data, "worker") or await store.get(api.db, store.DEFAULT_CODER)
    project_id = text(data, "project_id")
    if not isinstance(worker, str) or not worker:
        raise ApiError(422, "invalid", "worker is required (no default coder is set)")
    if not project_id:
        raise ApiError(422, "invalid", "project_id is required for a worker session")
    await api.projects.get_project(project_id)
    branch = data.get("branch") or {"mode": "new"}
    if not isinstance(branch, dict) or branch.get("mode") not in ("new", "existing"):
        raise ApiError(400, "bad_request", "branch.mode must be new or existing")
    name = str(branch.get("name") or "")
    base = text(data, "base") or text(branch, "base")
    in_place = bool(data.get("in_place"))
    if branch["mode"] == "existing":
        if not name:
            raise ApiError(422, "invalid", "an existing branch needs a name")
        # An explicit in_place flag names the owner checkout even when the
        # historical live-branch label is no longer a valid alias. Without it,
        # only @base and the legacy canonical default resolve there.
        ref = "@base" if in_place else name
        workspace = await api.projects.resolve_workspace(f"{project_id}/{ref}")
        in_place = in_place or bool(workspace["main_checkout"])
        if workspace["main_checkout"]:
            name = workspace["name"]
    elif name and not in_place:
        await api.projects.create_branch(project_id, name, base=base)
    return await api.workers.start(
        worker,
        project_id=project_id,
        prompt=prompt,
        branch=name,
        base=base,
        model=text(data, "model") or "",
        effort=text(data, "effort"),
        read_only=bool(data.get("read_only")),
        in_place=in_place,
        conversation_id=conversation_id or "",
    )


async def panels(api: Api, session_id: str) -> list[dict[str, Any]]:
    from .actions_routes import view_target

    target = await view_target(api, session_id)
    return [
        {"id": _panel_id(v), "title": v["title"], "icon": v["icon"], "plugin_id": v["plugin_id"]}
        for v in await api.plugins.views("side", target=target)
    ]


def _panel_id(view: dict[str, Any]) -> str:
    return str(view["id"]).split(".", 1)[1]


async def panel(api: Api, session_id: str, panel_id: str) -> dict[str, Any]:
    from .actions_routes import view_target

    target = await view_target(api, session_id)
    for view in await api.plugins.views("side", target=target):
        if _panel_id(view) == panel_id:
            data = await api.plugins.view_data(view["id"], target)
            return {**{k: data[k] for k in ("title", "icon", "data")}, "id": panel_id}
    raise not_found(f"panel {panel_id!r} for this session")


def routes(api: Api) -> list[BaseRoute]:
    async def list_sessions(request: Request) -> Response:
        kind = query(request, "kind")
        if kind is not None and kind not in KINDS:
            raise ApiError(400, "bad_request", "unknown kind")
        listed = await api.sessions.list_sessions(
            agent_id=query(request, "agent_id"),
            worker=query(request, "worker"),
            project_id=query(request, "project_id"),
            branch=query(request, "branch"),
            kind=kind,
            state=query(request, "state"),
            include_old=query_bool(request, "include_old"),
            q=query(request, "q"),
        )
        items = await with_models(api, listed)
        if request.query_params.get("limit") is None and query(request, "cursor") is None:
            return ok({"items": items})
        limit = query_int(request, "limit", 30, low=1, high=100)
        offset = _cursor(request, "cursor") or 0
        page = items[offset : offset + limit]
        end = offset + len(page)
        return ok(
            {
                "items": page,
                "total": len(items),
                "next_cursor": str(end) if end < len(items) else None,
            }
        )

    async def create_session(request: Request) -> Response:
        session_id = await start_session(api, await body(request))
        return created(await session_view(api, session_id))

    async def pick_target(request: Request) -> Response:
        wanted = text(await body(request), "text", required=True) or ""
        if not wanted.strip():
            raise ApiError(422, "invalid", "text must not be empty")
        return ok(await targets.pick(api, wanted))

    async def get_session(request: Request) -> Response:
        return ok(await session_view(api, path(request, "sessionId")))

    async def session_context(request: Request) -> Response:
        session_id = path(request, "sessionId")
        await api.sessions.get(session_id)
        last = await api.usage.last_prompt(session_id)
        window = api.models.context_window(last[0]) if last else None
        return ok(
            {
                "model": last[0] if last else None,
                "input_tokens": last[1] if last else None,
                "context_window": window,
            }
        )

    async def update_session(request: Request) -> Response:
        session_id = path(request, "sessionId")
        session = await session_view(api, session_id)
        data = await body(request)
        # null goes back to what it follows; leaving a field out keeps it.
        model, effort = (
            (text(data, key) or "") if key in data else None for key in ("model", "effort")
        )
        if session["kind"] == "worker":
            check_effort(effort, prakta_sdk.EFFORTS)
            if session.get("own_terminal"):
                raise ApiError(409, "read_only", session.get("read_only_reason") or "view only")
            try:
                await api.workers.configure(session_id, model=model, effort=effort)
            except NotImplementedError as exc:
                raise ApiError(409, "unsupported", str(exc)) from None
        else:
            check_model(api, model)
            check_effort(effort)
            if session.get("main_chat"):
                for key, value in (("model", model), ("effort", effort)):
                    if value is not None:
                        await api.agents.set_header(session["agent_id"], key, value or None)
            else:
                await api.routing.pick_model(session_id, model=model, effort=effort)
        return ok(await session_view(api, session_id))

    async def stop_session(request: Request) -> Response:
        session_id = path(request, "sessionId")
        session = await api.sessions.get(session_id)
        if session["kind"] == "worker":
            await api.workers.stop(session_id)
        else:
            conversation = await api.routing.conversation(session_id)
            task_id = conversation.get("current_task_id")
            if not task_id or session["status"] not in ("running", "waiting"):
                raise ApiError(409, "not_running", "the session is not running")
            await api.noeta_host.cancel(str(task_id), "stopped by the owner", turn_only=True)
        return ok(await session_view(api, session_id))

    async def mark_read(request: Request) -> Response:
        read = (await body(request)).get("read")
        if not isinstance(read, bool):
            raise ApiError(422, "invalid", "read must be true or false")
        session = await api.sessions.mark_read(path(request, "sessionId"), read=read)
        return ok((await with_models(api, [session]))[0])

    async def list_entries(request: Request) -> Response:
        session_id = path(request, "sessionId")
        after = _cursor(request, "after")
        if after is None:
            after = _cursor(request, "cursor")
        before = _cursor(request, "before")
        limit = query_int(request, "limit", 100, low=1, high=200)
        entries = await timeline(api, session_id)
        return ok(entry_page(entries, after=after, before=before, limit=limit))

    async def get_tool_call(request: Request) -> Response:
        seq, index = path(request, "seq"), path(request, "index")
        if not seq.isdigit() or not index.isdigit():
            raise not_found(f"tool call {seq}/{index}")
        return ok(await api.sessions.tool_call(path(request, "sessionId"), int(seq), int(index)))

    async def send_message(request: Request) -> Response:
        session_id = path(request, "sessionId")
        data = await body(request)
        message = text(data, "text", required=True) or ""
        if not message.strip():
            raise ApiError(422, "invalid", "text must not be empty")
        session = await api.sessions.get(session_id)
        if session.get("own_terminal"):
            raise ApiError(409, "read_only", session.get("read_only_reason") or "view only")
        before = {e["id"] for e in await timeline(api, session_id)}
        if session["kind"] == "worker":
            await api.workers.send(session_id, message)
        else:
            await api.routing.owner_message(message, conversation_id=session_id)
        return created({"entry": await sent_entry(api, session_id, message, before)})

    async def worker_events(request: Request) -> Response:
        session_id = path(request, "sessionId")
        session = await api.sessions.get(session_id)
        if session["kind"] != "worker":
            return ok({"items": []})
        return ok({"items": await api.workers.events(session_id)})

    async def session_diff(request: Request) -> Response:
        branch = await worker_branch(api, path(request, "sessionId"))
        return ok(await api.projects.diff(branch["id"]))

    async def session_file(request: Request) -> Response:
        branch = await worker_branch(api, path(request, "sessionId"))
        return ok(await api.projects.branch_file(branch["id"], path(request, "path")))

    async def session_preview(request: Request) -> Response:
        return ok(await api.sessions.preview(path(request, "sessionId")))

    async def session_trace(request: Request) -> Response:
        return ok(await api.sessions.session_trace(path(request, "sessionId")))

    async def session_panels(request: Request) -> Response:
        return ok({"items": await panels(api, path(request, "sessionId"))})

    async def session_panel(request: Request) -> Response:
        return ok(await panel(api, path(request, "sessionId"), path(request, "panelId")))

    session = "/api/sessions/{sessionId}"
    return [
        route("/api/sessions", list_sessions, "GET"),
        route("/api/sessions", create_session, "POST"),
        route("/api/sessions/target", pick_target, "POST"),
        route(session, get_session, "GET"),
        route(session, update_session, "PATCH"),
        route(session + "/context", session_context, "GET"),
        route(session + "/stop", stop_session, "POST"),
        route(session + "/read", mark_read, "POST"),
        route(session + "/entries", list_entries, "GET"),
        route(session + "/entries/{seq}/tools/{index}", get_tool_call, "GET"),
        route(session + "/messages", send_message, "POST"),
        route(session + "/worker-events", worker_events, "GET"),
        route(session + "/diff", session_diff, "GET"),
        route(session + "/files/{path:path}", session_file, "GET"),
        route(session + "/preview", session_preview, "GET"),
        route(session + "/trace", session_trace, "GET"),
        route(session + "/panels", session_panels, "GET"),
        route(session + "/panels/{panelId}", session_panel, "GET"),
    ]
