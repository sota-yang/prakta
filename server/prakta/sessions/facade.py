"""The ``sessions`` block: the shell's Session/SessionEntry read model.

The shell knows only "sessions" (Decision 30); this block is the one place
that merges noeta conversations and worker sessions into the shared
``Session``/``SessionEntry``/``Tree``/``Overview`` vocabulary of
schemas/api.yaml.
"""

# ruff: noqa: RUF001
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from typing import Any

import prakta_sdk
from prakta import Facade
from prakta.agents import AgentInfo, Agents
from prakta.asks import Asks
from prakta.db import Database
from prakta.live import Live
from prakta.noeta_host import NoetaHost, TurnEnd
from prakta.outputs import Outputs
from prakta.plugins import Plugins
from prakta.projects import ProjectError, Projects
from prakta.routing import Routing
from prakta.things import Participant, Things, TimelineEntry
from prakta.usage import SessionTokens, Usage
from prakta.workers import Workers

from .answers import mark_answers, only_keeps
from .normalize import (
    OWNER,
    Conversation,
    ConversationTimeline,
    Item,
    WorkerContext,
    as_dict,
    main_arg,
    number,
    output_entry,
    worker_timeline,
)
from .partials import PartialRelay
from .trace import (
    Step,
    entry_steps,
    in_order,
    running_at,
    seconds_worked,
    task_steps,
    worker_steps,
)

log = logging.getLogger("prakta.sessions")

#: Rows an agent shows in the tree before the rest go to "more".
TREE_ROWS = 3
#: Max worker sessions embedded per branch in the tree payload (newest first).
BRANCH_SESSIONS_CAP = 30
#: Full ask syncs happen every this many bridge rounds (sub-agent asks).
ASK_SYNC_ROUNDS = 10
#: Places where every reply is a message sent to somebody.
SENT_PLACES = ("chat", "agent")
#: How much of one part of a model call's context the shell gets.
CONTEXT_PART_CHARS = 20_000
OWN_TERMINAL_REASON = "正在终端中使用，此处只读"
WORKER_STATES = ("running", "waiting", "done", "failed", "cancelled", "interrupted")
#: The host must end where the URL's authority does: ``localhost.evil.com``
#: and ``localhost@evil.com`` are not local.
_LOCAL_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::\d+)?(?![^/?#\s\"'<>)])[^\s\"'<>)]*"
)
_CONTINUATION = re.compile(r"^(.*)\.(\d+)$")


async def _as_it_is(session: dict[str, Any]) -> dict[str, Any]:
    return session


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def _epoch(value: float | None) -> datetime | None:
    return datetime.fromtimestamp(value, UTC) if value else None


def _dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(value, int | float) and value:
        return datetime.fromtimestamp(float(value), UTC)
    return None


@dataclass(slots=True)
class _Context:
    """What one read of many sessions shares: loaded once."""

    agents: dict[str, AgentInfo]
    conversations: dict[str, dict[str, Any]]
    workers: dict[str, dict[str, Any]]
    worker_names: dict[str, tuple[str, str]]
    branch_bases: dict[str, str]
    open_asks: list[dict[str, Any]]
    #: ``session_reads`` rows; ``"*"`` is the cutoff for sessions without one.
    reads: dict[str, datetime | None]


class Sessions(Facade):
    """The one read model the shell sees.

    A conversation is a routing conversation (one noeta task per segment);
    a worker session is the workers block's. Both timelines normalise into
    ``SessionEntry`` items numbered in log order (``<session>#<seq>``), so
    pagination by seq is stable and live updates only append or change an
    entry in place.

    Live topics: ``tree`` and ``overview`` carry the whole payload
    (``snapshot`` and ``upsert``); ``session:<id>`` gets a ``snapshot``
    (``{"session", "items", "next_cursor"}``), ``append`` with each new
    ``SessionEntry``, and ``upsert`` with ``{"entry": ...}`` when an entry
    changes (a tool card grows), ``{"session": ...}`` when the session
    does, or a streamed reply fragment (:class:`PartialRelay`).
    ``sessions`` gets the same ``{"session": ...}`` upserts for every
    session, so a session started elsewhere reaches the index. New noeta
    events are followed with ``noeta_host.watch`` while a conversation is in
    a turn (started when a delivery is recorded); worker sessions are polled
    while they run.

    This block is the :class:`~prakta.things.ThingSource` of the things
    block.
    """

    dependencies = (
        Database,
        NoetaHost,
        Workers,
        Agents,
        Projects,
        Things,
        Asks,
        Routing,
        Usage,
        Live,
        Plugins,
        Outputs,
    )

    def __init__(
        self,
        db: Database,
        noeta_host: NoetaHost,
        workers: Workers,
        agents: Agents,
        projects: Projects,
        things: Things,
        asks: Asks,
        routing: Routing,
        usage: Usage,
        live: Live | None,
        plugins: Plugins,
        outputs: Outputs,
        *,
        poll_interval: float = 1.0,
    ) -> None:
        self.db = db
        self.noeta_host = noeta_host
        self.workers = workers
        self.agents = agents
        self.projects = projects
        self.things = things
        self.asks = asks
        self.routing = routing
        self.usage = usage
        self.live = live
        self._completed: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] = _as_it_is
        self.plugins = plugins
        self.outputs = outputs
        self.poll_interval = poll_interval
        self._published: dict[str, list[dict[str, Any]]] = {}
        self._published_session: dict[str, dict[str, Any]] = {}
        self._watchers: dict[str, asyncio.Task[None]] = {}
        self._worker_seen: dict[str, tuple[int, str, bool]] = {}
        self._dirty: set[str] = set()
        self._global_dirty = False
        self._wake = asyncio.Event()
        self._bridge: asyncio.Task[None] | None = None
        self._partials = PartialRelay(live, self._live_segment) if live is not None else None
        self._unsubscribe_deltas: Any = None
        things.register_source(self)
        things.add_listener(self._on_edge)
        outputs.add_listener(self._on_outputs)

    def complete_with(
        self, complete: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> None:
        """What the API adds to a session goes into the published ones too."""
        self._completed = complete

    # -- lifecycle -----------------------------------------------------------

    async def start(self) -> None:
        """Serve the live snapshots and follow conversations and workers."""
        if self._bridge is not None:
            return
        self.noeta_host.register_turn_end(self._on_turn_end)
        if self.live is not None:
            self.live.register_snapshot("tree", lambda topic: self.tree())
            self.live.register_snapshot("overview", lambda topic: self.overview())
            self.live.register_snapshot("session", self._session_snapshot)
            self.live.register_snapshot("sessions", self._sessions_snapshot)
        if self._partials is not None:
            self._unsubscribe_deltas = self.noeta_host.deltas(self._partials.add)
        self._bridge = asyncio.create_task(self._run_bridge(), name="prakta-sessions-bridge")

    async def stop(self) -> None:
        if self._unsubscribe_deltas is not None:
            self._unsubscribe_deltas()
            self._unsubscribe_deltas = None
        if self._partials is not None:
            self._partials.close()
        tasks = [t for t in (self._bridge, *self._watchers.values()) if t is not None]
        self._bridge = None
        self._watchers.clear()
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    # -- loading -------------------------------------------------------------

    async def _context(self) -> _Context:
        agents = {
            a.id: a for a in (*self.agents.deleted_agents(), *await self.agents.list_agents())
        }
        conversations = {c["id"]: c for c in await self.routing.conversations()}
        try:
            branch_bases = await self.projects.branch_bases()
        except (AttributeError, NotImplementedError, ProjectError):
            branch_bases = {}
        return _Context(
            agents=agents,
            conversations=conversations,
            workers=await self._worker_sessions(),
            worker_names=await self._worker_names(),
            branch_bases=branch_bases,
            open_asks=await self.asks.list_open(),
            reads=await self._reads(),
        )

    async def _reads(self) -> dict[str, datetime | None]:
        async with self.db.transaction() as conn:
            cursor = await conn.execute("SELECT session_id, read_at FROM prakta.session_reads")
            return {str(row[0]): row[1] for row in await cursor.fetchall()}

    async def _worker_sessions(self) -> dict[str, dict[str, Any]]:
        try:
            return {str(s["id"]): s for s in await self.workers.list_sessions()}
        except NotImplementedError:
            return {}

    async def _worker_names(self) -> dict[str, tuple[str, str]]:
        try:
            listed = await self.workers.list_workers()
        except NotImplementedError:
            return {}
        out = {}
        for worker in listed:
            key = str(worker.get("id") or worker.get("name") or "")
            title = self.plugins.title_for_worker(key)
            icon = self.plugins.icon_for_worker(key) or worker.get("icon") or key
            out[key] = (title or str(worker.get("name") or key), str(icon))
        return out

    def _agent_actor(self, ctx: _Context, agent_id: str) -> dict[str, Any]:
        info = ctx.agents.get(agent_id)
        actor: dict[str, Any] = {
            "kind": "agent",
            "id": agent_id,
            "name": info.name if info else agent_id,
        }
        if info is not None and info.color:
            actor["color"] = info.color
        if info is not None and info.icon:
            actor["icon"] = info.icon
        return actor

    def _worker_actor(self, ctx: _Context, worker: str) -> dict[str, Any]:
        name, icon = ctx.worker_names.get(worker, (worker, worker))
        return {"kind": "worker", "id": worker, "name": name, "icon": icon}

    def _teller(self, ctx: _Context, by: Mapping[str, Any]) -> dict[str, Any]:
        """Who told a Worker something: a Bot, or another Worker."""
        who = str(by.get("id") or "")
        if by.get("kind") == "agent":
            return self._agent_actor(ctx, who)
        return self._worker_actor(ctx, str((ctx.workers.get(who) or {}).get("worker") or who))

    async def _task(self, task_id: str) -> Any:
        if not task_id:
            return None
        try:
            return await self.noeta_host.task_row(task_id)
        except (KeyError, RuntimeError):
            return None

    @staticmethod
    def _segments(conv: dict[str, Any]) -> list[str]:
        current = str(conv.get("current_task_id") or "")
        if not current:
            return []
        match = _CONTINUATION.match(current)
        if match is None or match.group(1) != conv["id"]:
            return [current]
        return [conv["id"], *(f"{conv['id']}.{n}" for n in range(2, int(match.group(2)) + 1))]

    # -- sessions --------------------------------------------------------------

    def _conversation_place(
        self, ctx: _Context, conv: dict[str, Any]
    ) -> tuple[str, dict[str, Any], bool]:
        """Title, ``Place`` and whether it is a group chat."""
        place_kind = conv.get("place_kind")
        place = conv.get("place") or {}
        group = conv.get("chat_kind") == "group"
        chat_title = str(place.get("title") or place.get("chat_id") or "")
        if place_kind == "chat":
            title = f"群「{chat_title}」" if group else chat_title
            channel = str(place.get("channel") or "") or None
            return (
                title,
                {
                    "kind": "chat",
                    "channel": channel,
                    "icon": self.plugins.icon_for_channel(channel) if channel else None,
                    "chat_id": place.get("chat_id") or None,
                    "chat_title": title,
                },
                group,
            )
        if place_kind == "job":
            return chat_title, {"kind": "job", "channel": None}, False
        if place_kind == "task":
            return chat_title or "新任务", {"kind": "web"}, False
        if place_kind == "setup":
            return chat_title, {"kind": "web"}, False
        if place_kind == "agent":
            peer = str(conv.get("peer_agent_id") or "")
            return self._agent_actor(ctx, peer)["name"], {"kind": "web"}, False
        return self._agent_actor(ctx, str(conv["agent_id"]))["name"], {"kind": "web"}, False

    async def _conversation_view(self, ctx: _Context, conv: dict[str, Any]) -> dict[str, Any]:
        agent_id = str(conv["agent_id"])
        place_kind = conv.get("place_kind")
        place = conv.get("place") or {}
        title, place_view, group = self._conversation_place(ctx, conv)
        row = await self._task(str(conv.get("current_task_id") or ""))
        causes = await self.things.causes(conv["id"])
        open_asks = [a["id"] for a in ctx.open_asks if _shown_in(a, conv["id"])]
        now = None
        if open_asks or (row is not None and _waits_on_person(row)):
            status = "waiting"
        elif row is not None and _busy(row):
            status = "running"
            now = await self._conversation_now(conv)
        else:
            status = "idle"
        first = causes[0] if causes else None
        started_by, start_source = await self._conversation_starter(ctx, first)
        created = first.created_at if first else _epoch(row.created_at if row else None)
        stamps = [
            x
            for x in (
                _epoch(row.updated_at) if row is not None else None,
                created,
                causes[-1].created_at if causes else None,
            )
            if x is not None
        ]
        active_at = max(stamps) if stamps else None
        updated = active_at or datetime.now(UTC)
        created = created or updated
        thing_id = await self.things.thing_for(conv["id"], "conversation")
        root = await self._thing_root(thing_id)
        today = self.usage.local_day(updated) == self.usage.local_day()
        return {
            "id": conv["id"],
            "kind": "conversation",
            "title": title,
            "actor": self._agent_actor(ctx, agent_id),
            "place": place_view,
            "status": status,
            "state_text": None,
            "started_by": started_by,
            "start_source": start_source,
            "thing_id": thing_id or None,
            "parent_session_id": None,
            "root_session_id": root,
            "created_at": _iso(created),
            "updated_at": _iso(updated),
            "started_at": _iso(created),
            "ended_at": None if status in ("running", "waiting") else _iso(updated),
            "open_asks": open_asks,
            "today": today,
            "old_search_only": not today and status == "idle",
            "unread": _unread(ctx, conv["id"], active_at),
            "agent_id": agent_id,
            "channel": place.get("channel") or None if place_kind == "chat" else None,
            "is_group": group if place_kind == "chat" else None,
            "agent_chat": place_kind == "agent",
            "empty": active_at is None,
            "outsider": bool(conv.get("outsider")),
            "main_chat": place_kind == "owner_dm",
            "model": conv.get("model") or None,
            "effort": conv.get("effort") or None,
            "trigger": None,
            "workspace_gone": False,
            "can_continue": True,
            "can_merge": False,
            "base": None,
            "now": now,
        }

    async def _worker_view(self, ctx: _Context, ws: dict[str, Any]) -> dict[str, Any]:
        session_id = str(ws["id"])
        start = await self.things.start_of(session_id, "worker")
        open_asks = [a["id"] for a in ctx.open_asks if _shown_in(a, session_id)]
        state = str(ws.get("state") or "running")
        status = "waiting" if open_asks else (state if state in WORKER_STATES else "running")
        started_by_raw = as_dict(ws.get("started_by"))
        start_kind = start.started_by if start else str(started_by_raw.get("kind") or "owner")
        own_terminal = start_kind == "terminal" or started_by_raw.get("kind") == "terminal"
        if start_kind == "conversation_turn" or started_by_raw.get("kind") == "agent":
            parent = ctx.conversations.get(str(ws.get("conversation_id") or ""))
            agent_id = str(parent["agent_id"]) if parent else str(started_by_raw.get("id") or "")
            started_by: dict[str, Any] | None = self._agent_actor(ctx, agent_id)
            start_source = "agent"
        else:
            started_by = dict(OWNER)
            start_source = "terminal" if own_terminal else "owner"
        ended = _dt(ws.get("ended_at"))
        active_at = _dt(ws.get("last_activity_at")) or ended or _dt(ws.get("started_at"))
        started = _dt(ws.get("started_at")) or datetime.now(UTC)
        updated = active_at or started
        thing_id = await self.things.thing_for(session_id, "worker") or ws.get("thing_id") or None
        report = [
            {"label": str(r.get("label") or ""), "text": str(r.get("text") or "")}
            for r in ws.get("report") or []
            if isinstance(r, dict)
        ]
        effort = ws.get("effort")
        today = self.usage.local_day(updated) == self.usage.local_day()
        elapsed = int(((ended or datetime.now(UTC)) - started).total_seconds() // 60)
        workspace_gone = bool(ws.get("workspace_gone"))
        branch_id = ws.get("branch_id") or None
        branch_busy = bool(branch_id) and any(
            other.get("branch_id") == branch_id and other.get("state") in ("running", "waiting")
            for other in ctx.workers.values()
        )
        return {
            "id": session_id,
            "kind": "worker",
            "title": str(ws.get("title") or ws.get("branch") or session_id),
            "actor": self._worker_actor(ctx, str(ws.get("worker") or "")),
            "place": {
                "kind": "branch",
                "project_id": ws.get("project_id") or None,
                "branch": ws.get("branch") or None,
            },
            "status": status,
            "state_text": ws.get("state_text") or None,
            "started_by": started_by,
            "start_source": start_source,
            "thing_id": thing_id,
            "parent_session_id": ws.get("conversation_id") or None,
            "root_session_id": await self._thing_root(thing_id),
            "created_at": _iso(started),
            "updated_at": _iso(updated),
            "started_at": _iso(started),
            "ended_at": _iso(ended),
            "open_asks": open_asks,
            "today": today,
            "old_search_only": not today and status not in ("running", "waiting"),
            # The owner's own terminal run moves because the owner is typing
            # in it; it never counts as unseen.
            "unread": not own_terminal and _unread(ctx, session_id, active_at),
            "worker": ws.get("worker") or None,
            "project_id": ws.get("project_id") or None,
            "branch": ws.get("branch") or None,
            "branch_id": branch_id,
            "cwd": ws.get("cwd") or None,
            "workspace_gone": workspace_gone,
            "workspace_gone_at": ws.get("workspace_gone_at"),
            "can_continue": not workspace_gone and not own_terminal,
            "can_merge": not workspace_gone
            and bool(branch_id)
            and not own_terminal
            and not branch_busy,
            "base": ctx.branch_bases.get(str(branch_id)) if branch_id else None,
            "machine_id": ws.get("machine_id") or None,
            "model": ws.get("model") or None,
            "effort": effort if effort in prakta_sdk.EFFORTS else None,
            "read_only": bool(ws.get("read_only")) or own_terminal,
            "own_terminal": own_terminal,
            "read_only_reason": OWN_TERMINAL_REASON
            if own_terminal and state == "running"
            else None,
            "now": await self._now(ws) if state == "running" else None,
            "elapsed_minutes": max(elapsed, 0),
            "changes": ws.get("changes") if isinstance(ws.get("changes"), dict) else None,
            "pr_id": ws.get("pr_id") or None,
            "report": report or None,
        }

    async def _now(self, ws: dict[str, Any]) -> str | None:
        """The running tool call, ``Bash `` and a trailing ``+N -M`` stripped."""
        records = await self.workers.events(str(ws.get("run_id") or ""))
        for record in reversed(records):
            event = as_dict(record.get("event")) or record
            if event.get("type") == "tool" and event.get("phase") == "start":
                arg = as_dict(event.get("arg"))
                name = str(event.get("name") or "")
                text = main_arg(arg) if name == "Bash" else f"{name} {main_arg(arg)}".strip()
                return re.sub(r"\s+\+\d+(\s+[−-]\d+)?$", "", text) or None
            if event.get("type") in ("said", "asked"):
                return None
        return None

    async def _conversation_now(self, conv: dict[str, Any]) -> str | None:
        """The agent's live tool call, shown in the overview's running rows."""
        current = str(conv.get("current_task_id") or "")
        if not current:
            return None
        try:
            events = await self.noeta_host.events(current)
        except (KeyError, RuntimeError):
            return None
        for event in reversed(events):
            if event.type == "ToolFinished":
                return None
            if event.type == "ToolStarted":
                call = as_dict(event.data.get("call"))
                name = str(call.get("name") or "")
                arg = as_dict(call.get("input"))
                text = main_arg(arg) if name == "Bash" else f"{name} {main_arg(arg)}".strip()
                return re.sub(r"\s+\+\d+(\s+[−-]\d+)?$", "", text) or None
        return None

    async def _thing_root(self, thing_id: str | None) -> str | None:
        if not thing_id:
            return None
        brief = await self.things.brief(thing_id)
        return brief["root_session_id"] if brief else None

    async def _conversation_starter(
        self, ctx: _Context, first: Any
    ) -> tuple[dict[str, Any], str | None]:
        """Who started a conversation (its first cause) and the
        ``start_source``."""
        if first is None:
            return dict(OWNER), None
        if first.kind == "channel_message":
            if first.speaker:
                return first.speaker, None
            deliveries = await self.routing.deliveries(first.session_id)
            speaker = next(
                (
                    d["speaker"]
                    for d in deliveries
                    if d["task_id"] == first.task_id and int(d["inbox_seq"]) == first.turn_seq
                ),
                None,
            )
            return speaker or {"kind": "person", "id": first.ref, "name": ""}, None
        if first.kind == "agent_message":
            sender = ctx.conversations.get(first.ref)
            agent_id = str(sender["agent_id"]) if sender else first.ref
            return self._agent_actor(ctx, agent_id), "agent"
        if first.kind == "schedule":
            return {"kind": "system", "id": "schedule", "name": "自动化"}, "schedule"
        return dict(OWNER), None

    async def _view(self, ctx: _Context, session_id: str) -> dict[str, Any]:
        if session_id in ctx.workers:
            return await self._worker_view(ctx, ctx.workers[session_id])
        conv = ctx.conversations.get(session_id)
        if conv is None and session_id.startswith("dm-"):
            # Canonical owner-DM id for an agent (the demo world uses
            # dm-<agent>); create it on first open instead of at seed time,
            # so an untouched DM does not inflate today's conversation count.
            conv = await self.routing.owner_dm(session_id.removeprefix("dm-"))
        if conv is None:
            try:
                conv = await self.routing.conversation(session_id)
            except (KeyError, LookupError):
                raise KeyError(session_id) from None
        return await self._conversation_view(ctx, conv)

    async def get(self, session_id: str) -> dict[str, Any]:
        """One session (``Session`` shape); raises ``KeyError``."""
        return await self._view(await self._context(), session_id)

    async def mark_read(self, session_id: str, *, read: bool) -> dict[str, Any]:
        """Mark a session read or unread for the owner; returns it (``Session``
        shape) and republishes it and the tree. Raises ``KeyError``."""
        view = await self.get(session_id)
        async with self.db.transaction() as conn:
            # Never before the session's own last activity: a worker's clock
            # (a remote machine's) may run ahead of this server's now().
            await conn.execute(
                "INSERT INTO prakta.session_reads (session_id, read_at) "
                "VALUES (%(id)s, CASE WHEN %(read)s THEN GREATEST(now(), %(at)s) END) "
                "ON CONFLICT (session_id) DO UPDATE SET read_at = EXCLUDED.read_at",
                {"id": session_id, "read": read, "at": _dt(view["updated_at"])},
            )
        self._mark(session_id)
        return {**view, "unread": not read and not view.get("own_terminal")}

    async def list_sessions(
        self,
        *,
        agent_id: str | None = None,
        worker: str | None = None,
        project_id: str | None = None,
        branch: str | None = None,
        kind: str | None = None,
        state: str | None = None,
        include_old: bool = False,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        """Sessions ordered by last activity (``Session`` shape)."""
        del include_archived
        ctx = await self._context()
        return await self._list(
            ctx,
            agent_id=agent_id,
            worker=worker,
            project_id=project_id,
            branch=branch,
            kind=kind,
            state=state,
            include_old=include_old,
            q=q,
        )

    async def _list(
        self,
        ctx: _Context,
        *,
        agent_id: str | None = None,
        worker: str | None = None,
        project_id: str | None = None,
        branch: str | None = None,
        kind: str | None = None,
        state: str | None = None,
        include_old: bool = True,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        views = []
        if kind in (None, "conversation"):
            for conv in ctx.conversations.values():
                # Setting something up stands beside that thing's page only.
                if conv.get("place_kind") != "setup":
                    views.append(await self._conversation_view(ctx, conv))
        if kind in (None, "worker"):
            for ws in ctx.workers.values():
                views.append(await self._worker_view(ctx, ws))
        needle = (q or "").strip().lower()
        out = []
        for view in views:
            if agent_id is not None and view.get("agent_id") != agent_id:
                if not (view["kind"] == "worker" and _starter_agent(view) == agent_id):
                    continue
            if worker is not None and view.get("worker") != worker:
                continue
            if project_id is not None and view.get("project_id") != project_id:
                continue
            if branch is not None and view.get("branch") != branch:
                continue
            if state is not None and view["status"] != state:
                continue
            if not include_old and view["old_search_only"]:
                continue
            if needle and needle not in _searchable(view):
                continue
            out.append(view)
        out.sort(key=lambda v: v["updated_at"] or "", reverse=True)
        return out

    async def workers_of(self, conversation_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """The Workers each conversation started, oldest first:
        ``{id, title, actor, status}``."""
        out: dict[str, list[dict[str, Any]]] = {}
        if not conversation_ids:
            return out
        wanted = set(conversation_ids)
        names = await self._worker_names()
        started = [
            ws
            for ws in (await self._worker_sessions()).values()
            if ws.get("conversation_id") in wanted
        ]
        for ws in sorted(started, key=lambda ws: str(ws.get("started_at") or "")):
            name, icon = names.get(str(ws["worker"]), (str(ws["worker"]), str(ws["worker"])))
            out.setdefault(str(ws["conversation_id"]), []).append(
                {
                    "id": str(ws["id"]),
                    "title": str(ws.get("title") or ws.get("branch") or ws["id"]),
                    "actor": {"kind": "worker", "id": ws["worker"], "name": name, "icon": icon},
                    "status": ws["state"],
                }
            )
        return out

    async def workspace_sessions(
        self,
        project_id: str,
        branch: str,
        *,
        limit: int = BRANCH_SESSIONS_CAP,
        offset: int = 0,
    ) -> dict[str, Any]:
        """One older-runs page for a workspace incarnation. ``offset`` is
        encoded as an opaque cursor by the API layer. ``@gone/<name>`` pages
        the detached historical rows grouped under that display name."""
        listed = await self.list_sessions(project_id=project_id, kind="worker", include_old=True)
        if branch.startswith("@gone/"):
            name = branch.removeprefix("@gone/")
            matching = [s for s in listed if s.get("workspace_gone") and s.get("branch") == name]
        else:
            workspace = await self.projects.resolve_workspace(f"{project_id}/{branch}")
            if workspace["main_checkout"]:
                matching = [
                    s for s in listed if not s.get("branch_id") and not s.get("workspace_gone")
                ]
            else:
                cwd = workspace["cwd"]
                matching = [
                    s
                    for s in listed
                    if not s.get("workspace_gone")
                    and (
                        s.get("branch_id") == workspace["id"]
                        or (not s.get("branch_id") and s.get("cwd") == cwd)
                    )
                ]
        page = matching[offset : offset + limit]
        end = offset + len(page)
        return {
            "items": page,
            "total": len(matching),
            "next_cursor": str(end) if end < len(matching) else None,
        }

    async def search(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Sessions whose title, actor or status text matches ``query``."""
        return (await self.list_sessions(include_old=True, q=query))[:limit]

    # -- entries ---------------------------------------------------------------

    async def _items(self, ctx: _Context, session_id: str) -> list[Item]:
        if session_id in ctx.workers:
            ws = ctx.workers[session_id]
            start = await self.things.start_of(session_id, "worker")
            starter: dict[str, Any] | None = None
            if start is not None and start.started_by == "conversation_turn":
                parent = ctx.conversations.get(start.from_session_id)
                if parent is not None:
                    starter = self._agent_actor(ctx, str(parent["agent_id"]))
            records = await self.workers.events(str(ws.get("run_id") or ""))
            items = worker_timeline(
                WorkerContext(
                    session=ws,
                    actor=self._worker_actor(ctx, str(ws.get("worker") or "")),
                    start=start,
                    starter=starter,
                    asks=await self.asks.rows(session_id=session_id),
                    who=lambda by: self._teller(ctx, by),
                ),
                records,
            )
            if handed_over := await self._handed_over(ctx, session_id):
                items += [Item(output_entry(o), o["created_at"]) for o in handed_over]
                items.sort(key=lambda item: item.at)
            mark_answers(items, is_note=lambda _: False, shown=True)
            return number(session_id, items)
        conv = ctx.conversations.get(session_id)
        if conv is None:
            try:
                conv = await self.routing.conversation(session_id)
            except (KeyError, LookupError):
                raise KeyError(session_id) from None
        agent_id = str(conv["agent_id"])
        causes = await self.things.causes(conv["id"])
        deliveries = await self.routing.deliveries(conv["id"])
        place = conv.get("place") or {}
        timeline = ConversationTimeline(
            Conversation(
                session_id=conv["id"],
                agent=self._agent_actor(ctx, agent_id),
                place_kind=str(conv.get("place_kind") or "owner_dm"),
                channel=str(place.get("channel") or ""),
                is_group=conv.get("chat_kind") == "group",
                causes={(c.task_id, c.turn_seq): c for c in causes},
                deliveries={(d["task_id"], int(d["inbox_seq"])): d for d in deliveries},
                starts=await self.things.starts_from(conv["id"]),
                asks=await self.asks.rows(session_id=conv["id"]),
                workers=ctx.workers,
                agent_conversations={
                    str(c["agent_id"]): str(c["id"])
                    for c in ctx.conversations.values()
                    if c.get("place_kind") == "agent"
                    and c.get("peer_agent_id") == agent_id
                    and bool(c.get("outsider")) == bool(conv.get("outsider"))
                },
                outputs=await self._handed_over(ctx, str(conv["id"])),
            )
        )
        memories = []
        for task_id in self._segments(conv):
            try:
                events = await self.noeta_host.events(task_id)
                spoke = (await self.noeta_host.task_row(task_id)).agent
            except (KeyError, RuntimeError):
                continue
            # A conversation handed over keeps showing who said what.
            timeline.agent = self._agent_actor(ctx, spoke)
            timeline.fold(task_id, events)
            if (memory := self.noeta_host.memory_dir(spoke)) is not None:
                memories.append(memory)
        items = timeline.finish()
        mark_answers(
            items,
            is_note=lambda item: only_keeps(item, memories),
            shown=conv.get("place_kind") not in SENT_PLACES,
        )
        return number(conv["id"], items)

    async def entries(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> list[dict[str, Any]]:
        """Ordered ``SessionEntry`` items after ``after_seq`` (or a page
        ``cursor``); raises ``KeyError``."""
        page = await self.entry_page(
            session_id, cursor=cursor or (str(after_seq) if after_seq else None), limit=limit
        )
        return page["items"]

    async def entry_page(
        self, session_id: str, *, cursor: str | None = None, limit: int | None = 100
    ) -> dict[str, Any]:
        """A ``SessionEntryPage``: entries after ``cursor`` (a seq) and the
        cursor of the next page when more follow."""
        items = await self._items(await self._context(), session_id)
        after = int(cursor) if cursor and cursor.isdigit() else 0
        rest = [item.entry for item in items if item.entry["seq"] > after]
        page = rest[:limit] if limit else rest
        more = len(page) < len(rest)
        return {"items": page, "next_cursor": str(page[-1]["seq"]) if more and page else None}

    async def _handed_over(self, ctx: _Context, session_id: str) -> list[dict[str, Any]]:
        return [
            {**row, "actor": self._maker(ctx, row["made_by"])}
            for row in await self.outputs.handed_over(session_id)
        ]

    def _maker(self, ctx: _Context, made_by: dict[str, Any]) -> dict[str, Any]:
        if made_by["kind"] == "agent":
            return self._agent_actor(ctx, str(made_by["id"]))
        if made_by["kind"] == "worker":
            return self._worker_actor(ctx, str(made_by["id"]))
        return dict(OWNER)

    async def _on_outputs(self, session_id: str) -> None:
        self._mark(session_id)

    async def tool_call(self, session_id: str, seq: int, index: int) -> dict[str, Any]:
        """Step ``index`` of the tool card at ``seq``, its input and result
        uncut; raises ``KeyError``."""
        items = await self._items(await self._context(), session_id)
        card = next((i for i in items if i.entry["seq"] == seq), None)
        whole = card.extra.get("whole") if card is not None else None
        if not whole or not 0 <= index < len(whole):
            raise KeyError(f"{session_id}#{seq}/{index}")
        return dict(whole[index])

    # -- ThingSource -----------------------------------------------------------

    async def participant(self, session_id: str, kind: str) -> Participant | None:
        ctx = await self._context()
        if kind == "worker":
            ws = ctx.workers.get(session_id)
            if ws is None:
                return None
            where = "/".join(str(x) for x in (ws.get("project_id"), ws.get("branch")) if x)
            return Participant(
                session_id=session_id,
                kind="worker",
                actor=self._worker_actor(ctx, str(ws.get("worker") or "")),
                title=str(ws.get("title") or ws.get("branch") or session_id),
                subtitle=where or None,
                # Its report still has to reach the conversation that waits for it.
                busy=ws.get("state") in ("running", "waiting")
                or bool(ws.get("conversation_id") and not ws.get("handed_back")),
                last_at=_dt(ws.get("last_activity_at")),
                parent_session_id=ws.get("conversation_id") or None,
                read_only=bool(ws.get("read_only")),
            )
        conv = ctx.conversations.get(session_id)
        if conv is None:
            return None
        title, place, group = self._conversation_place(ctx, conv)
        row = await self._task(str(conv.get("current_task_id") or ""))
        return Participant(
            session_id=session_id,
            kind="conversation",
            actor=self._agent_actor(ctx, str(conv["agent_id"])),
            title=title,
            subtitle=place.get("chat_title") if place["kind"] == "chat" else None,
            busy=row is not None and _busy(row),
            last_at=_epoch(row.updated_at) if row is not None else None,
            is_group=group,
        )

    async def timeline(self, session_id: str, kind: str) -> Sequence[TimelineEntry]:
        ctx = await self._context()
        try:
            items = await self._items(ctx, session_id)
        except KeyError:
            return []
        return [TimelineEntry(i.entry, i.at, i.cause_id, i.extra) for i in items]

    # -- trace -----------------------------------------------------------------

    async def trace(self, session_id: str) -> dict[str, Any]:
        """What a conversation or a Worker did, step by step (``SessionTrace``);
        raises ``KeyError``."""
        ctx = await self._context()
        steps = await self._steps(ctx, session_id)
        ids = [session_id, *(s.id for s in steps if s.kind == "worker" and s.id != session_id)]
        used = sum((await self.usage.of_sessions(ids)).values(), SessionTokens())
        ends = [s.ended or s.at for s in steps]
        return {
            "session_id": session_id,
            "started_at": _iso(min((s.at for s in steps), default=None)),
            "ended_at": _iso(max(ends, default=None)),
            "totals": {
                "seconds": seconds_worked(steps, datetime.now(UTC)),
                "calls": sum(s.kind == "model" for s in steps),
                "tools": sum(s.kind == "tool" for s in steps),
                "failed": sum(s.state == "failed" for s in steps),
                "tokens": used.as_dict(),
            },
            "steps": [s.row() for s in steps],
        }

    async def trace_step(self, session_id: str, step_id: str) -> dict[str, Any]:
        """One step whole (``TraceStepDetail``); raises ``KeyError``."""
        return (await self._step(session_id, step_id)).whole()

    async def trace_context(self, session_id: str, step_id: str) -> dict[str, Any]:
        """What a model call was sent (``CallContext``); raises ``KeyError``
        when the step is none."""
        step = await self._step(session_id, step_id)
        if step.kind != "model":
            raise KeyError(step_id)
        task_id, _, seq = step_id.rpartition(":")
        context = await self.noeta_host.context_at(task_id, int(seq))
        return {
            "model": context.model,
            "window": context.window,
            "window_known": context.window_known,
            "measured": step.tokens.input if step.tokens else None,
            "estimated": sum(part.tokens for part in context.parts),
            "parts": [
                {
                    "kind": part.kind,
                    "name": part.name,
                    "tokens": part.tokens,
                    "text": part.text[:CONTEXT_PART_CHARS],
                    "cut": len(part.text) > CONTEXT_PART_CHARS,
                }
                for part in context.parts
            ],
        }

    async def _step(self, session_id: str, step_id: str) -> Step:
        steps = await self._steps(await self._context(), session_id)
        found = next((s for s in steps if s.id == step_id), None)
        if found is None:
            raise KeyError(f"{session_id}/{step_id}")
        return found

    async def _steps(self, ctx: _Context, session_id: str) -> list[Step]:
        if session_id in ctx.workers:
            return in_order(await self._worker_steps(ctx, session_id, None))

        def who(handoff: Mapping[str, Any]) -> dict[str, Any]:
            if handoff.get("direction") == "child_ended":
                return self._worker_actor(ctx, str(handoff.get("child_worker") or ""))
            return self._agent_actor(ctx, str(handoff.get("from_agent_id") or ""))

        steps = entry_steps(await self._items(ctx, session_id), who)
        conv = ctx.conversations.get(session_id) or await self.routing.conversation(session_id)
        calls: dict[tuple[str, str], Step] = {}
        for task_id in self._segments(conv):
            row = await self._task(task_id)
            if row is None:
                continue
            events = await self.noeta_host.events(task_id)
            done, called = task_steps(task_id, events, live=row.status != "ended")
            steps += done
            calls |= {(task_id, call_id): step for call_id, step in called.items()}
        for start in await self.things.starts_from(session_id):
            if start.session_kind != "worker" or start.session_id not in ctx.workers:
                continue
            by = calls.get((start.task_id, start.call_id)) or running_at(steps, start.created_at)
            steps += await self._worker_steps(ctx, start.session_id, by.id if by else None)
        return in_order(steps)

    async def _worker_steps(self, ctx: _Context, session_id: str, parent: str | None) -> list[Step]:
        worker = ctx.workers[session_id]
        return [
            *worker_steps(
                worker,
                await self.workers.events(str(worker.get("run_id") or "")),
                actor=self._worker_actor(ctx, str(worker.get("worker") or "")),
                tokens=(await self.usage.of_sessions([session_id])).get(session_id),
                parent=parent,
            ),
            *entry_steps(await self._items(ctx, session_id), dict, parent=session_id, replies=True),
        ]

    # -- tree ------------------------------------------------------------------

    async def tree(self, query: str | None = None) -> dict[str, Any]:
        """The left rail (``Tree``): agents with their live conversations
        and the worker sessions they started, projects with branches;
        ``query`` keeps rows whose name matches."""
        ctx = await self._context()
        sessions = await self._list(ctx)
        needle = (query or "").strip().lower()
        live_branches = await self._live_branch_keys()
        open_ask_things = {a.get("thing_id") for a in ctx.open_asks if a.get("thing_id")}
        agents_out = []
        ordered_agents = sorted(
            (a for a in ctx.agents.values() if not a.deleted),
            key=lambda a: (not a.is_owner_assistant, a.name.casefold()),
        )
        for order, info in enumerate(ordered_agents):
            own = [
                s for s in sessions if s["kind"] == "conversation" and s.get("agent_id") == info.id
            ]
            own_ids = {c["id"] for c in own}
            dm_id = next(
                (
                    c["id"]
                    for c in ctx.conversations.values()
                    if c["agent_id"] == info.id and c.get("place_kind") == "owner_dm"
                ),
                f"dm-{info.id}",
            )
            # Agent-to-agent conversations live inside the other chats'
            # threads, not as top-level rows under either agent.
            listed = [s for s in own if s["id"] != dm_id and not s.get("agent_chat")]
            # Scheduled runs fold into one group instead of crowding the rows.
            scheduled = [s for s in listed if _scheduled(s)]
            listed = [s for s in listed if not _scheduled(s)]
            started = [
                s
                for s in sessions
                if s["kind"] == "worker"
                and not s.get("own_terminal")
                and s.get("parent_session_id") in own_ids
                and (
                    s["status"] in ("running", "waiting")
                    or (
                        s["status"] == "done"
                        and (s.get("project_id"), s.get("branch")) in live_branches
                        and s.get("thing_id") in open_ask_things
                    )
                )
            ]
            rows, overflow = _agent_rows(listed)
            if needle:
                rows = [s for s in listed if needle in _searchable(s)]
                started = [s for s in started if needle in _searchable(s)]
                scheduled = [s for s in scheduled if needle in _searchable(s)]
                overflow = 0
            asks = sum(len(s["open_asks"]) for s in own if s["open_asks"])
            dm = next((s for s in own if s["id"] == dm_id and not s["empty"]), None)
            busy = any(s["status"] == "running" for s in own) or any(
                s["status"] == "running" for s in started
            )
            agents_out.append(
                {
                    "agent": {
                        **({"icon": info.icon} if info.icon else {}),
                        **({"effort": info.effort} if info.effort else {}),
                        "id": info.id,
                        "name": info.name,
                        "color": info.color or "",
                        "model": info.model or "",
                        "order": order,
                        "is_owner_assistant": info.is_owner_assistant,
                        "paused": info.paused,
                        "description": info.description or None,
                        "dm_session_id": dm_id,
                        "skills": list(info.skills),
                        "open_asks": asks,
                        "busy": busy,
                    },
                    "sessions": [_tree_session(s, self.usage.tz) for s in rows],
                    "worker_sessions": [_tree_session(s, self.usage.tz) for s in started],
                    "scheduled_sessions": [_tree_session(s, self.usage.tz) for s in scheduled],
                    "open_asks": asks,
                    "busy": busy,
                    "dm": _tree_session(dm, self.usage.tz) if dm else None,
                    "dm_unread": bool(dm and dm["unread"]),
                    "overflow_count": overflow,
                }
            )
        projects, quiet = await self._tree_projects(ctx, sessions, needle, self.usage.tz)
        installed = await self.plugins.list_installed()
        plugin_error = any(p.get("enabled") and p.get("error") for p in installed)
        return {
            "agents": agents_out,
            "projects": projects,
            "quiet_projects": quiet,
            "plugin_error": plugin_error,
            "open_ask_count": len(ctx.open_asks),
        }

    async def _live_branch_keys(self) -> set[tuple[Any, Any]]:
        """``(project_id, branch)`` pairs whose branch row still exists; a
        merged branch is removed with its worktree."""
        try:
            projects = await self.projects.list_projects()
        except NotImplementedError:
            return set()
        keys: set[tuple[Any, Any]] = set()
        for project in projects:
            try:
                branches = await self.projects.list_branches(project["id"])
            except NotImplementedError:
                continue
            keys.update((project["id"], b["name"]) for b in branches)
        return keys

    async def _tree_projects(
        self,
        ctx: _Context,
        sessions: list[dict[str, Any]],
        needle: str,
        tz: tzinfo | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        workers = [s for s in sessions if s["kind"] == "worker" and s.get("project_id")]
        try:
            projects = await self.projects.list_projects()
        except NotImplementedError:
            projects = []
        known = {p["id"] for p in projects}
        for ws in workers:
            if ws["project_id"] not in known:
                known.add(ws["project_id"])
                projects.append(
                    {
                        "id": ws["project_id"],
                        "machine_id": ws.get("machine_id") or "",
                        "tier": "active",
                    }
                )
        out, quiet = [], []
        for project in projects:
            pid = str(project["id"])
            if project.get("tier") == "quiet":
                quiet.append(_project_view(project))
                continue
            try:
                branches = await self.projects.list_branches(project["id"])
            except (NotImplementedError, ProjectError):
                branches = []
            branch_ids = {str(b["id"]) for b in branches if b.get("id")}
            # The owner checkout has one stable identity. Its live git branch
            # is metadata, not the route key, so switching branches in place
            # neither moves old sessions nor invalidates @base tabs.
            base_row: dict[str, Any] | None = None
            if project.get("path"):
                try:
                    base_row = await self.projects.main_checkout_row(project)
                except Exception as exc:  # noqa: BLE001 -- fall back to @base
                    log.debug("live base-checkout row failed for %s: %s", project.get("id"), exc)
                if base_row is None:
                    live = str(project.get("default_branch") or "main")
                    base_row = {
                        "id": f"{project['id']}/@base",
                        "name": "@base",
                        "live_branch": live,
                        "base": live,
                        "main_checkout": True,
                    }
                branches.append(base_row)

            def belongs(
                branch: dict[str, Any],
                session: dict[str, Any],
                _pid: str = pid,
                _project_path: str = str(project.get("path") or ""),
            ) -> bool:
                if session["project_id"] != _pid or session.get("workspace_gone"):
                    return False
                branch_id = session.get("branch_id")
                if branch.get("main_checkout"):
                    return (
                        not branch_id
                        and bool(_project_path)
                        and session.get("cwd") == _project_path
                    )
                if branch_id:
                    return branch_id == branch.get("id")
                # Legacy named-worktree rows with a NULL branch id bind only
                # by their recorded directory, never by name alone.
                return bool(branch.get("worktree_path")) and (
                    session.get("cwd") == branch["worktree_path"]
                )

            def make_row(
                branch: dict[str, Any],
                on: list[dict[str, Any]],
                *,
                gone: bool = False,
                _pid: str = pid,
            ) -> dict[str, Any]:
                latest = on[0] if on else None
                live = any(s["status"] in ("running", "waiting") for s in on) or (
                    latest is not None and latest["today"]
                )
                asks = sum(len(s["open_asks"]) for s in on)
                busy = any(s["status"] in ("running", "waiting") for s in on)
                base = branch.get("base") or branch.get("base_branch")
                # The owner's title, else the workspace's first run's title.
                title = branch.get("title") or (
                    None if branch.get("main_checkout") or not on else on[-1]["title"]
                )
                return {
                    "id": str(branch.get("id") or f"{_pid}/{branch['name']}"),
                    "name": str(branch["name"]),
                    "title": title,
                    "listed_as": "idle" if gone else ("live" if live else "idle"),
                    "main_checkout": bool(branch.get("main_checkout")),
                    "live_branch": branch.get("live_branch"),
                    "base": None if gone else base,
                    "workspace_gone": gone,
                    "can_merge": not gone and not branch.get("main_checkout") and not busy,
                    "session": _tree_session(latest, tz) if latest else None,
                    # `on` is newest-first; the tree keeps a recent window and
                    # exposes the cursor/count for the older-sessions action.
                    "sessions": [_tree_session(s, tz) for s in on[:BRANCH_SESSIONS_CAP]],
                    "session_count": len(on),
                    "older_sessions_count": max(0, len(on) - BRANCH_SESSIONS_CAP),
                    "has_more_sessions": len(on) > BRANCH_SESSIONS_CAP,
                    "sessions_next_cursor": (
                        str(BRANCH_SESSIONS_CAP) if len(on) > BRANCH_SESSIONS_CAP else None
                    ),
                    "changes": branch.get("changes") or (latest or {}).get("changes"),
                    "age_label": None,
                    "open_asks": asks,
                }

            rows = []
            for branch in branches:
                on = [s for s in workers if belongs(branch, s)]
                if (
                    needle
                    and needle not in str(branch["name"]).lower()
                    and needle not in str(branch.get("title") or "").lower()
                    and needle not in str(branch.get("live_branch") or "").lower()
                    and not any(needle in _searchable(s) for s in on)
                ):
                    continue
                rows.append(make_row(branch, on))

            # Deleted incarnations get non-resolvable rows. In particular they
            # are never matched into a new branch with the same display name.
            detached: dict[str, list[dict[str, Any]]] = {}
            for session in workers:
                if session["project_id"] != pid:
                    continue
                missing_row = bool(
                    session.get("branch_id") and session["branch_id"] not in branch_ids
                )
                if not session.get("workspace_gone") and not missing_row:
                    continue
                detached.setdefault(str(session.get("branch") or "unknown"), []).append(session)
            for name, on in detached.items():
                if (
                    needle
                    and needle not in name.lower()
                    and not any(needle in _searchable(s) for s in on)
                ):
                    continue
                rows.append(
                    make_row(
                        {
                            "id": f"{project['id']}/@gone/{name}",
                            "name": name,
                        },
                        on,
                        gone=True,
                    )
                )
            # Live rows first; within each group newest session activity first
            # (stable second sort keeps the activity order). Branches with no
            # session sort last by their empty timestamp.
            rows.sort(
                key=lambda r: str((r.get("session") or {}).get("updated_at") or ""),
                reverse=True,
            )
            rows.sort(key=lambda r: r["listed_as"] != "live")
            # Projects with no branches at all are the prototype's "其余 N 个"
            # quiet group (blog, dotfiles, ...); anything with a branch stays
            # in the main rail even when every branch is idle.
            if not rows and not needle:
                quiet.append(_project_view(project))
                continue
            out.append(
                {
                    "project": _project_view(project, rows),
                    "branches": rows,
                    "idle_count": sum(1 for r in rows if r["listed_as"] == "idle"),
                    "open_asks": sum(r["open_asks"] for r in rows),
                }
            )
        return out, quiet

    # -- overview --------------------------------------------------------------

    async def overview(self, day: date | None = None) -> dict[str, Any]:
        """The overview (``Overview``): waiting asks, running sessions with
        their thing, and the day's conversations per agent/worker."""
        day = day or self.usage.local_day()
        ctx = await self._context()
        sessions = await self._list(ctx)
        running = []
        terminal = []
        for session in sessions:
            if session["status"] != "running":
                continue
            thing_id = session.get("thing_id")
            title, chain = session["title"], [session["actor"]]
            if thing_id:
                with contextlib.suppress(KeyError):
                    thing = await self.things.get(thing_id)
                    title = thing["title"] or title
                    chain = await self.things.chain(thing_id) or chain
            row = {"session": session, "title": title, "thing_id": thing_id, "chain": chain}
            # The owner's own terminal sessions read as a separate, quieter
            # kind and stay after Prakta-started work.
            (terminal if session.get("own_terminal") else running).append(row)
        running.extend(terminal)
        today: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for session in sessions:
            updated = _dt(session["updated_at"])
            if updated is None or self.usage.local_day(updated) != day or _scheduled(session):
                continue
            actor = session["actor"]
            today.setdefault((actor["kind"], actor["id"]), []).append(session)
        conversations = []
        for group in sorted(today.values(), key=lambda g: -len(g)):
            row = {
                "actor": group[0]["actor"],
                "count": len(group),
                "with_others": sum(1 for s in group if s.get("outsider")),
            }
            summary = _today_summary(group)
            if summary:
                row["sub"] = summary
            conversations.append(row)
        return {
            "day": day.isoformat(),
            "open_asks": ctx.open_asks,
            "running": running,
            "conversations_today": conversations,
        }

    # -- preview ---------------------------------------------------------------

    async def preview(self, session_id: str) -> dict[str, Any]:
        """The browser pane (``Preview``): the last local dev-server URL a
        worker's tool output printed, if any."""
        ctx = await self._context()
        ws = ctx.workers.get(session_id)
        if ws is None:
            await self._view(ctx, session_id)
            return {"url": None, "title": None, "status": "unknown"}
        url = None
        for record in await self.workers.events(str(ws.get("run_id") or "")):
            event = as_dict(record.get("event")) or record
            if event.get("type") == "tool" and event.get("phase") == "end":
                found = _LOCAL_URL.findall(str(event.get("result") or ""))
                if found:
                    url = found[-1].rstrip(".,;")
        if url is None:
            return {"url": None, "title": None, "status": "unknown"}
        status = "running" if ws.get("state") in ("running", "waiting") else "stopped"
        return {"url": url, "title": ws.get("branch") or None, "status": status}

    # -- live ------------------------------------------------------------------

    async def _session_snapshot(self, topic: str) -> dict[str, Any]:
        session_id = topic.split(":", 1)[1] if ":" in topic else ""
        ctx = await self._context()
        session = await self._view(ctx, session_id)
        items = [i.entry for i in await self._items(ctx, session_id)]
        self._published[session_id] = items
        self._published_session[session_id] = session
        return {"session": session, "items": items, "next_cursor": None}

    async def _sessions_snapshot(self, topic: str) -> dict[str, Any]:
        return {"items": await self.list_sessions()}

    async def _live_segment(self, task_id: str) -> str | None:
        """The conversation whose live noeta task ``task_id`` is; ``None``
        for any other task (a sub-agent's)."""
        conv = await self.routing.conversation(task_id)
        return str(conv["id"]) if conv.get("current_task_id") == task_id else None

    async def _on_edge(self, session_id: str, kind: str) -> None:
        self._mark(session_id)
        if kind == "conversation":
            self._follow(session_id)

    async def _on_turn_end(self, turn: TurnEnd) -> None:
        try:
            conv = await self.routing.conversation(turn.root_id)
        except (KeyError, LookupError):
            return
        self._mark(str(conv["id"]))
        await self.things.refresh(str(conv["id"]), "conversation")

    def _mark(self, session_id: str) -> None:
        self._dirty.add(session_id)
        self._global_dirty = True
        self._wake.set()

    def _follow(self, session_id: str) -> None:
        if self._bridge is None or session_id in self._watchers:
            return
        self._watchers[session_id] = asyncio.create_task(
            self._watch(session_id), name=f"prakta-sessions-watch-{session_id}"
        )

    async def _watch(self, session_id: str) -> None:
        try:
            conv = await self.routing.conversation(session_id)
            task_id = str(conv.get("current_task_id") or "")
            row = await self._task(task_id)
            if row is None:
                return
            async for event in self.noeta_host.watch(task_id, row.last_seq):
                self._mark(session_id)
                on = event.data.get("on") if event.type == "Waiting" else None
                if on in ("approval", "question"):
                    await self.asks.sync_noeta_tree(task_id)
                if event.type == "TaskEnded" or on == "input":
                    break
            await self.things.refresh(session_id, "conversation")
        except (KeyError, RuntimeError):
            return
        except Exception:
            log.exception("sessions: following %s failed", session_id)
        finally:
            self._watchers.pop(session_id, None)
            self._mark(session_id)

    async def _run_bridge(self) -> None:
        rounds = 0
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.poll_interval)
            self._wake.clear()
            rounds += 1
            try:
                await self._poll_workers()
                if rounds % ASK_SYNC_ROUNDS == 0:
                    await self.asks.sync()
                dirty, self._dirty = self._dirty, set()
                for session_id in dirty:
                    await self.publish_session(session_id)
                if self._global_dirty:
                    self._global_dirty = False
                    await self._publish_global()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("sessions: bridge round failed")

    async def _poll_workers(self) -> None:
        for session_id, ws in (await self._worker_sessions()).items():
            run_id = str(ws.get("run_id") or "")
            state = str(ws.get("state") or "")
            handed_back = bool(ws.get("handed_back"))
            seen = self._worker_seen.get(run_id)
            if (
                seen is not None
                and state not in ("running", "waiting")
                and seen[1:] == (state, handed_back)
            ):
                continue
            count = len(await self.workers.events(run_id))
            if seen == (count, state, handed_back):
                continue
            self._worker_seen[run_id] = (count, state, handed_back)
            await self.asks.sync_worker(ws)
            await self.things.refresh(session_id, "worker")
            self._dirty.add(session_id)
            self._global_dirty = True

    async def publish_session(self, session_id: str) -> None:
        """Publish what changed in a session since it was last published:
        new entries as ``append``, changed ones and the session as ``upsert``."""
        if self.live is None:
            return
        ctx = await self._context()
        try:
            session = await self._view(ctx, session_id)
            items = [i.entry for i in await self._items(ctx, session_id)]
        except KeyError:
            return
        if self._partials is not None:
            self._partials.flush(session_id)
        topic = f"session:{session_id}"
        old = self._published.get(session_id, [])
        for index, entry in enumerate(items):
            if index >= len(old):
                await self.live.publish_now(topic, "append", entry)
            elif entry != old[index]:
                await self.live.publish_now(topic, "upsert", {"entry": entry})
        if self._published_session.get(session_id) != session:
            shown = await self._completed(dict(session))
            await self.live.publish_now(topic, "upsert", {"session": shown})
            conv = ctx.conversations.get(session_id)
            if conv is None or conv.get("place_kind") != "setup":
                await self.live.publish_now("sessions", "upsert", {"session": shown})
        self._published[session_id] = items
        self._published_session[session_id] = session

    async def _publish_global(self) -> None:
        if self.live is None:
            return
        await self.live.publish_now("tree", "upsert", await self.tree())
        await self.live.publish_now("overview", "upsert", await self.overview())


def _waits_on_person(row: Any) -> bool:
    """Parked on a question or an approval, whether or not the asks block
    has picked the request up yet."""
    return row.status == "waiting" and row.waiting_on in ("question", "approval")


def _today_summary(group: list[dict[str, Any]]) -> str | None:
    """One actor's sessions today in a few words: its group chats and how
    many DMs, or for a worker how many branches (reviewed or worked on)."""
    if group[0]["actor"].get("kind") == "worker":
        branches = {s.get("branch") for s in group if s.get("branch")}
        if all(s.get("read_only") for s in group):
            return f"查看了 {len(branches) or len(group)} 个分支的变更"
        return f"{len(branches) or len(group)} 个分支"
    chats = [s for s in group if (s.get("place") or {}).get("kind") == "chat"]
    groups = [
        str((s.get("place") or {}).get("chat_title") or s["title"])
        .removeprefix("群「")
        .removesuffix("」")
        for s in chats
        if s.get("is_group")
    ]
    dms = sum(1 for s in chats if not s.get("is_group"))
    parts = []
    if groups:
        parts.append("、".join(groups[:3]) + ("等" if len(groups) > 3 else ""))
    if dms:
        parts.append(f"{dms} 个私聊")
    return "，".join(parts) or None


def _unread(ctx: _Context, session_id: str, active_at: datetime | None) -> bool:
    """Active since the owner last read it, or marked unread. A session with
    no row of its own is read up to the ``"*"`` cutoff."""
    if session_id in ctx.reads:
        read_at = ctx.reads[session_id]
        if read_at is None:
            return True
    else:
        read_at = ctx.reads.get("*")
    return active_at is not None and read_at is not None and active_at > read_at


def _busy(row: Any) -> bool:
    if row.status in ("ready", "running"):
        return True
    return row.status == "waiting" and row.waiting_on not in (None, "input")


def _scheduled(view: dict[str, Any]) -> bool:
    """A schedule's or plugin job's own conversation (``place_kind`` job)."""
    return view["kind"] == "conversation" and view["place"].get("kind") == "job"


def _shown_in(ask: dict[str, Any], session_id: str) -> bool:
    return ask["session_id"] == session_id or session_id in (ask.get("also_shown_in") or [])


def _starter_agent(view: dict[str, Any]) -> str | None:
    started = view.get("started_by") or {}
    return started.get("id") if started.get("kind") == "agent" else None


def _searchable(view: dict[str, Any]) -> str:
    parts = [
        view.get("title"),
        view["actor"].get("name"),
        view.get("state_text"),
        view.get("branch"),
    ]
    return " ".join(str(p) for p in parts if p).lower()


def _agent_rows(listed: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Waiting, then running, then unread, then today's idle ones up to the
    row budget (at least one idle one); the rest are counted."""
    rank = {"waiting": 0, "running": 1}
    active = sorted((s for s in listed if s["status"] in rank), key=lambda s: rank[s["status"]])
    unread = [s for s in listed if s["status"] not in rank and s["unread"]]
    idle = [s for s in listed if s["status"] not in rank and not s["unread"] and s["today"]]
    rows = active + unread + idle[: max(1, TREE_ROWS - len(active) - len(unread))]
    # The shown rows first, then the rest: the shell lists the first
    # len(sessions) - overflow_count and offers the others under "更多".
    shown = {s["id"] for s in rows}
    return rows + [s for s in listed if s["id"] not in shown], len(listed) - len(rows)


def _tree_time_label(view: dict[str, Any], tz: tzinfo | None) -> str | None:
    updated = _dt(view.get("updated_at"))
    if updated is None:
        return None
    local = updated.astimezone(tz)
    if view["today"]:
        return local.strftime("%H:%M")
    return f"{local.month:02d}-{local.day:02d}"


def _tree_session(view: dict[str, Any], tz: tzinfo | None = None) -> dict[str, Any]:
    # Chat rows carry the channel/plugin icon; worker rows keep their actor icon.
    icon = (
        view["actor"].get("icon") if view["kind"] == "worker" else view.get("place", {}).get("icon")
    )
    return {
        "id": view["id"],
        "title": view["title"],
        "kind": view["kind"],
        "status": view["status"],
        "state_text": view.get("state_text"),
        "channel": view.get("channel"),
        "is_group": bool(view.get("is_group")),
        "icon": icon,
        "time_label": _tree_time_label(view, tz),
        "today": view["today"],
        "open_asks": len(view["open_asks"]),
        "worker": view.get("worker"),
        "branch": view.get("branch"),
        "now": view.get("now"),
        "changes": view.get("changes"),
        "updated_at": view.get("updated_at"),
        "own_terminal": bool(view.get("own_terminal")),
        "trigger": view.get("trigger"),
        "unread": bool(view.get("unread")),
    }


def _project_view(project: dict[str, Any], rows: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    view = {
        "id": str(project["id"]),
        "machine_id": str(project.get("machine_id") or ""),
        "tier": project.get("tier") or "active",
    }
    for key in ("machine_name", "path", "remote_url", "default_branch", "check_command"):
        if key in project:
            view[key] = project[key]
    view["live_session_ids"] = [
        r["session"]["id"] for r in rows if r["listed_as"] == "live" and r["session"]
    ]
    view["idle_branch_names"] = [r["name"] for r in rows if r["listed_as"] == "idle"]
    view["branch_count"] = len(rows)
    return view
