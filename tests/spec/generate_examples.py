"""Generate schemas/examples/*.json from the read-only demo dataset.

By default the source is the web gallery fixture; set ``PRAKTA_DEMO_DATA``
to use another dataset. Generated JSON files are committed: the web team
and seed team work from them without the source dataset.

Run: ``uv run python tests/spec/generate_examples.py``
"""

# ruff: noqa: RUF001  # verbatim Chinese copy is required in the fixtures

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "schemas" / "examples"
DEFAULT_DEMO = REPO_ROOT / "web/shell/src/gallery/fixtures/demo-data.json"
DEMO_PATH = Path(os.environ.get("PRAKTA_DEMO_DATA", DEFAULT_DEMO))

CST = timezone(timedelta(hours=8))
CLOCK = datetime(2026, 12, 16, 14, 32, tzinfo=CST)

#: Any RFC1918 address in the source artifacts is replaced with a public
#: example host; no concrete intranet address is stored in the repo.
INTRANET_IP_RE = re.compile(r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2}\b")

KIND_CODES = {
    "渠道": "channel",
    "工人": "worker",
    "连接": "connection",
    "首页卡片": "card",
    "能力": "capability",
}

EFFORT_CODES = {"低": "low", "中": "medium", "高": "high"}
EFFORT_LABELS = {v: k for k, v in EFFORT_CODES.items()}
#: The demo dataset has no read state: a chat that got a reply and a finished
#: review are what the owner has not looked at yet.
DEMO_UNREAD = {"cs-user1", "r502"}
#: The demo world has no unbound chat: the owner's @ in a group not yet bound.
UNBOUND_CHAT = {
    "channel": "tg",
    "chat_id": "-1009001",
    "chat_title": "relaydesk 内测群",
    "chat_kind": "group",
    "last_sender_id": "owner",
    "last_sender_name": "主人",
    "last_sender_is_owner": True,
    "last_seen_at": "2026-12-16T13:58:00+08:00",
}


def scrub(value: Any) -> Any:
    """Replace intranet IPs and local paths so nothing private enters the repo."""
    if isinstance(value, str):
        value = INTRANET_IP_RE.sub("prakta.example", value)
        value = re.sub(r"/home/[A-Za-z0-9._-]+", "/home/owner", value)
        return value
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    return value


def iso(dt: datetime) -> str:
    return dt.isoformat()


def parse_at(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return fallback


def hhmm_to_at(text: str | None, day: datetime) -> datetime | None:
    if not text or not re.fullmatch(r"\d{1,2}:\d{2}", text):
        return None
    hour, minute = (int(part) for part in text.split(":"))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


class Builder:
    def __init__(self, demo: dict[str, Any]) -> None:
        self.d = demo
        self.agents = {a["id"]: a for a in demo["agents"]}
        self.workers = {w["id"]: w for w in demo["workers"]}
        self.agent_by_name = {a["name"]: a["id"] for a in demo["agents"]}
        self.worker_by_name = {w["name"]: w["id"] for w in demo["workers"]}
        self.asks = {a["id"]: a for a in demo["asks"]}
        self.things = {t["id"]: t for t in demo["things"]}
        self.projects = {p["id"]: p for p in demo["projects"]}
        self.machines = {m["id"]: m for m in demo["machines"]}
        self.sessions: dict[str, dict[str, Any]] = {}
        for conv in demo["conversations"]:
            self.sessions[conv["id"]] = conv
        for worker in demo["worker_sessions"]:
            self.sessions[worker["id"]] = worker
        self.manifest: list[dict[str, str]] = []
        self.files: dict[str, Any] = {}
        #: Edited file path -> its diff lines, for edit steps' input.
        self.hunks: dict[str, list[dict[str, str]]] = {
            f["path"]: f.get("hunk_lines", [])
            for d in demo["repo_content"]["diffs"]
            for f in d.get("files", [])
        }

    # ---- actors ----------------------------------------------------------
    def actor(self, kind: str, id_: str, name: str, **extra: Any) -> dict[str, Any]:
        ref: dict[str, Any] = {"kind": kind, "id": id_, "name": name}
        if extra.get("color"):
            ref["color"] = extra["color"]
        if extra.get("icon"):
            ref["icon"] = extra["icon"]
        return ref

    def agent_actor(self, agent_id: str) -> dict[str, Any]:
        agent = self.agents.get(agent_id)
        if agent:
            return self.actor(
                "agent", agent_id, agent["name"], color=agent.get("color"), icon=agent.get("icon")
            )
        return self.actor("agent", agent_id, agent_id)

    def worker_actor(self, worker_id: str) -> dict[str, Any]:
        worker = self.workers.get(worker_id)
        if worker:
            return self.actor("worker", worker_id, worker["name"], icon=worker.get("icon"))
        return self.actor("worker", worker_id, worker_id)

    def owner_actor(self) -> dict[str, Any]:
        return self.actor("owner", "owner", "你")

    def person_actor(self, person_id: str, name: str) -> dict[str, Any]:
        return self.actor("person", person_id or f"p:{name}", name)

    # ---- timestamps ------------------------------------------------------
    def session_created(self, session: dict[str, Any]) -> datetime:
        return parse_at(session.get("time_at"), CLOCK)

    def entry_at(self, item: dict[str, Any], session: dict[str, Any], seq: int) -> datetime:
        if item.get("at"):
            return parse_at(item["at"], self.session_created(session))
        if item.get("t"):
            mapped = hhmm_to_at(item["t"], self.session_created(session))
            if mapped:
                return mapped
        # Stable fallback: session clock minus (last seq - seq) minutes so ordering holds.
        base = self.session_created(session)
        return base - timedelta(minutes=max(0, 40 - seq))

    # ---- sessions --------------------------------------------------------
    def status_code(self, raw: str) -> str:
        return {"run": "running", "wait": "waiting"}.get(raw, raw)

    def session_actor(self, session: dict[str, Any]) -> dict[str, Any]:
        if session.get("kind") == "worker" or session.get("worker"):
            return self.worker_actor(session["worker"])
        return self.agent_actor(session.get("agent_id", "main"))

    def place(self, session: dict[str, Any]) -> dict[str, Any]:
        if session.get("branch") or session.get("project_id"):
            return {
                "kind": "branch",
                "project_id": session.get("project_id"),
                "branch": session.get("branch"),
            }
        if session.get("kind") == "job" or session.get("trigger"):
            return {"kind": "job", "channel": session.get("channel")}
        if session.get("channel"):
            return {
                "kind": "chat",
                "channel": session["channel"],
                "chat_title": session.get("title"),
            }
        return {"kind": "web"}

    def started_by(self, session: dict[str, Any]) -> dict[str, Any] | None:
        source = session.get("started_by")
        if source == "agent":
            parent = session.get("parent_session_id")
            parent_session = self.sessions.get(parent or "")
            agent_id = parent_session.get("agent_id") if parent_session else None
            if not agent_id and parent_session and parent_session.get("worker"):
                return self.worker_actor(parent_session["worker"])
            return self.agent_actor(agent_id or "main")
        if source in ("owner", "owner_in_terminal"):
            return self.owner_actor()
        if session.get("kind") == "job" or session.get("schedule_id"):
            return self.actor("system", "schedule", "定时任务")
        # Conversations: inbound chats were started by the first outside person.
        if session.get("channel"):
            for item in session.get("messages", []):
                if item.get("kind") == "channel.in":
                    return self.person_actor(item.get("from_person", ""), item.get("from", ""))
        return self.owner_actor()

    def open_ask_ids(self, session_id: str) -> list[str]:
        result = []
        for ask in self.d["asks"]:
            if ask["status"] != "open":
                continue
            if ask["session_id"] == session_id or session_id in ask.get("also_shown_in", []):
                result.append(ask["id"])
        return result

    def map_session(self, session: dict[str, Any]) -> dict[str, Any]:
        created = self.session_created(session)
        updated = iso(parse_at(session.get("time_at"), created)) or ""
        today = CLOCK.date().isoformat()
        is_worker = bool(session.get("worker"))
        out: dict[str, Any] = {
            "id": session["id"],
            "kind": "worker" if is_worker else "conversation",
            "title": session["title"],
            "actor": self.session_actor(session),
            "place": self.place(session),
            "status": self.status_code(session.get("state", "idle")),
            "state_text": session.get("state_text"),
            "started_by": self.started_by(session),
            "start_source": {
                "owner": "owner",
                "agent": "agent",
                "owner_in_terminal": "terminal",
            }.get(session.get("started_by", ""), "schedule" if session.get("trigger") else None),
            "thing_id": session.get("thing_id"),
            "parent_session_id": session.get("parent_session_id"),
            "root_session_id": session.get("thing_id") and session["id"],
            "created_at": iso(created),
            "updated_at": updated,
            "started_at": iso(created),
            "ended_at": None,
            "open_asks": self.open_ask_ids(session["id"]),
            "today": session.get("today", updated.startswith(today)),
            "old_search_only": session.get("old_search_only", False),
            "unread": session["id"] in DEMO_UNREAD,
        }
        if not is_worker:
            out.update(
                {
                    "agent_id": session.get("agent_id"),
                    "channel": session.get("channel"),
                    "is_group": session.get("is_group"),
                    "outsider": session.get("kind") == "chat",
                    "trigger": session.get("trigger"),
                    # Conversation sessions carry their agent's model.
                    "model": session.get("model")
                    or (self.agents.get(session.get("agent_id", ""), {}).get("model")),
                }
            )
        else:
            changes = session.get("changes")
            own_terminal = session.get("started_by") == "owner_in_terminal"
            # r502 is the read-only second review on fix-502 (only reads, never edits).
            read_only = bool(session.get("read_only")) or session["id"] == "r502"
            out.update(
                {
                    "worker": session["worker"],
                    "project_id": session.get("project_id"),
                    "branch": session.get("branch"),
                    "branch_id": session.get("branch_id"),
                    "machine_id": self.projects.get(session.get("project_id", ""), {}).get(
                        "machine_id", "dev"
                    ),
                    "model": session.get("model"),
                    "effort": EFFORT_CODES.get(session.get("effort") or ""),
                    "read_only": read_only,
                    "own_terminal": own_terminal,
                    "read_only_reason": session.get("read_only_reason")
                    or ("只看不改的复审" if session["id"] == "r502" else None),
                    "now": session.get("now"),
                    "elapsed_minutes": session.get("elapsed_minutes"),
                    "changes": self.map_change(changes) if changes else None,
                    "pr_id": session.get("pr_id"),
                    "report": [self.map_report_line(r) for r in session.get("report", [])]
                    if session.get("report")
                    else None,
                }
            )
        if session.get("state") in ("done", "idle") and session.get("time_at"):
            out["ended_at"] = iso(parse_at(session["time_at"], created))
        return scrub(out)

    def map_change(self, changes: dict[str, Any]) -> dict[str, Any]:
        if not changes:
            return None
        return {
            "added": changes.get("added"),
            "removed": changes.get("removed"),
            "added_count": int(re.sub(r"\D", "", changes["added"]))
            if changes.get("added")
            else None,
            "removed_count": int(re.sub(r"\D", "", changes["removed"]))
            if changes.get("removed")
            else None,
        }

    def map_report_line(self, line: dict[str, Any] | list[Any]) -> dict[str, Any]:
        if isinstance(line, list):  # pragma: no cover - defensive
            return {"label": "", "text": "。".join(str(x) for x in line)}
        return {"label": line.get("label", ""), "text": line["text"]}

    # ---- entries ---------------------------------------------------------
    def map_tool_step(self, step: dict[str, Any], live: bool) -> dict[str, Any]:
        output = step.get("output")
        if output is None:
            status = "running" if live else "completed"
        else:
            status = "completed"
        tool = {
            "name": step.get("tool", "tool"),
            "arg": step.get("args", ""),
            "status": status,
            "result": output,
            "input": self.tool_input(step),
        }
        if output:
            tool["result_lines"] = output.count("\n") + 1
        return tool

    def tool_input(self, step: dict[str, Any]) -> dict[str, Any]:
        """The input the step's tool got, rebuilt from its rendered args; an
        edit of a file the demo diffs carries the lines it replaced."""
        name = step.get("tool", "")
        arg = str(step.get("args", ""))
        if name == "Bash":
            return {"command": arg}
        if name == "Grep":
            return {"pattern": arg}
        path = re.sub(r"\s+\+\d+(\s+[−-]\d+)?$", "", arg)
        lines = self.hunks.get(path, [])
        if name == "Edit" and lines:
            body = [line["text"] for line in lines if line["type"] != "hunk"]
            old = [t[1:] for t in body if not t.startswith("+")]
            new = [t[1:] for t in body if not t.startswith("-")]
            return {"file_path": path, "old_string": "\n".join(old), "new_string": "\n".join(new)}
        if name == "Write" and lines:
            content = "\n".join(line["text"][1:] for line in lines if line["type"] == "add")
            return {"file_path": path, "content": content}
        return {"file_path": path}

    def map_entry(self, item: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        seq = item["seq"]
        at = self.entry_at(item, session, seq)
        kind_raw = item["kind"]
        entry: dict[str, Any] = {
            "id": item["id"],
            "seq": seq,
            "at": iso(at),
            "speaker": self.entry_speaker(item, session),
        }
        if kind_raw == "day":
            entry["kind"] = "divider"
            entry["label"] = item.get("label", "今天")
            return scrub(entry)

        if kind_raw == "tool":
            steps = item.get("steps", [])
            tools = [self.map_tool_step(s, bool(item.get("live"))) for s in steps]
            entry["kind"] = "tool"
            entry["tools"] = tools
            if tools:
                entry["tool"] = tools[0]
            entry["duration"] = item.get("duration")
            entry["live"] = bool(item.get("live"))
            if item.get("visible_in_chat") is not None:
                entry["visible_in_chat"] = item["visible_in_chat"]
            return scrub(entry)

        if kind_raw == "wait":
            entry["kind"] = "ask"
            entry["ask_id"] = item.get("ask_id")
            entry["text"] = None
            entry["side_talk"] = item.get("visible_in_chat") is False
            return scrub(entry)

        if kind_raw == "note":
            entry["kind"] = "note"
            entry["text"] = item.get("text")
            entry["icon"] = item.get("icon")
            entry["side_talk"] = item.get("visible_in_chat") is False
            return scrub(entry)

        if kind_raw in ("spawn", "send", "inbox", "child.ended"):
            entry["kind"] = "handoff"
            entry["text"] = (
                item.get("text_derived_from_child_brief")
                or item.get("text_derived_from_child_report")
                or item.get("text")
            )
            handoff: dict[str, Any] = {
                "direction": {
                    "spawn": "spawn",
                    "send": "send",
                    "inbox": "inbox",
                    "child.ended": "child_ended",
                }[kind_raw]
            }
            if item.get("child_session"):
                handoff["child_session_id"] = item["child_session"]
            if item.get("child_worker"):
                handoff["child_worker"] = item["child_worker"]
            if item.get("to_session"):
                handoff["to_session_id"] = item["to_session"]
            if item.get("from_session"):
                handoff["from_session_id"] = item["from_session"]
            if item.get("to_agent"):
                handoff["to_agent_id"] = item["to_agent"]
            if item.get("from_agent"):
                handoff["from_agent_id"] = item["from_agent"]
            if item.get("cwd"):
                handoff["cwd"] = item["cwd"]
            if item.get("report"):
                handoff["report"] = [self.map_report_line(r) for r in item["report"]]
            entry["handoff"] = handoff
            entry["side_talk"] = True
            return scrub(entry)

        if kind_raw == "ended":
            entry["kind"] = "message"
            entry["text"] = item.get("text_rendered")
            if item.get("report"):
                entry["report"] = [self.map_report_line(r) for r in item["report"]]
            return scrub(entry)

        # message kinds: owner.say / channel.in / channel.out / say
        entry["kind"] = "message"
        text = item.get("text")
        entry["text"] = text
        if kind_raw == "owner.say":
            entry["speaker"] = self.owner_actor()
            entry["signature"] = {"via": item.get("via")} if item.get("via") else None
            entry["via"] = item.get("via")
        elif kind_raw == "channel.in":
            entry["speaker"] = self.person_actor(item.get("from_person", ""), item.get("from", ""))
            if item.get("from_agent"):
                entry["speaker"] = self.agent_actor(item["from_agent"])
        elif kind_raw == "channel.out":
            agent_id = item.get("agent", session.get("agent_id"))
            entry["speaker"] = self.agent_actor(agent_id)
            entry["signature"] = {"sent_as_owner_account": bool(item.get("sent_as_owner_account"))}
        else:  # say
            actor_id = item.get("agent")
            if session.get("worker") and actor_id in self.workers:
                entry["speaker"] = self.worker_actor(actor_id)
            else:
                entry["speaker"] = self.agent_actor(actor_id or session.get("agent_id", "main"))
            if item.get("via"):
                entry["via"] = item["via"]
        if item.get("visible_in_chat") is not None:
            entry["visible_in_chat"] = item["visible_in_chat"]
            entry["side_talk"] = not item["visible_in_chat"]
        else:
            entry["side_talk"] = False
        return scrub(entry)

    def entry_speaker(self, item: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        kind_raw = item["kind"]
        if kind_raw == "owner.say":
            return self.owner_actor()
        if kind_raw == "channel.in":
            if item.get("from_agent"):
                return self.agent_actor(item["from_agent"])
            return self.person_actor(item.get("from_person", ""), item.get("from", ""))
        # Inbox/handoff rows name the sender, not the session's own actor.
        if kind_raw in ("inbox", "send", "spawn", "child.ended"):
            sender = item.get("from_agent")
            if sender and sender in self.agents:
                return self.agent_actor(sender)
            if sender and sender in self.workers:
                return self.worker_actor(sender)
            if item.get("from_person"):
                return self.person_actor(item["from_person"], item.get("from", item["from_person"]))
            from_session = item.get("from_session")
            if from_session:
                source = self.sessions.get(from_session)
                if source is not None:
                    return self.session_actor(source)
        actor_id = item.get("agent") or session.get("agent_id") or session.get("worker") or "main"
        if session.get("worker") and actor_id in self.workers:
            return self.worker_actor(actor_id)
        if actor_id in self.agents:
            return self.agent_actor(actor_id)
        return self.actor("system", actor_id, actor_id)

    def entries_for(self, session_id: str) -> list[dict[str, Any]]:
        session = self.sessions[session_id]
        raw_items = session.get("messages") or session.get("events") or []
        return [{**self.map_entry(item, session), "session_id": session_id} for item in raw_items]

    # ---- asks / things ---------------------------------------------------
    def ask_chain(self, ask: dict[str, Any]) -> list[dict[str, Any]]:
        """ActorRef[] of the thing the ask belongs to, in pass-through order."""
        thing_id = ask.get("thing_id")
        trace = next(
            (t for t in self.d["traces"] if t["id"] == thing_id or t.get("ask_id") == thing_id),
            None,
        )
        if trace is None:
            return []
        chain: list[dict[str, Any]] = []
        for lane in trace.get("lanes", []):
            if lane.get("owner"):
                actor = dict(self.owner_actor())
                actor["name"] = lane.get("name", "你")
            elif lane.get("agent"):
                actor = self.agent_actor(lane["agent"])
            else:
                actor = self.person_actor(lane.get("id", ""), lane.get("name", lane["id"]))
            if not chain or chain[-1] != actor:
                chain.append(actor)
        return chain

    def map_ask(self, ask: dict[str, Any]) -> dict[str, Any]:
        primary = self.sessions.get(ask["session_id"], {})
        is_worker_primary = bool(primary.get("worker"))
        options = [
            {"label": opt, "description": None} if isinstance(opt, str) else dict(opt)
            for opt in ask.get("options", [])
        ]
        out: dict[str, Any] = {
            "id": ask["id"],
            "source": "worker" if is_worker_primary else "conversation",
            "session_id": ask["session_id"],
            "also_shown_in": ask.get("also_shown_in", []),
            "thing_id": ask.get("thing_id"),
            "title": ask.get("title"),
            "question": ask["question"],
            "facts": ask.get("facts", []),
            "options": options,
            "allow_text": ask.get("free_text_allowed", True),
            "draft": ask.get("draft"),
            "quote": ask.get("quote"),
            "extra_actions": ask.get("extra_actions", []),
            "state": "answered" if ask.get("status") == "done" else "open",
            "answer": None,
            "answered_at": None,
            "created_at": iso(parse_at(ask.get("at"), CLOCK)),
            "notified_channels": [],
            "chain": self.ask_chain(ask),
        }
        return scrub(out)

    def map_thing(self, thing: dict[str, Any]) -> dict[str, Any]:
        status = {
            "waiting_on_you": "waiting",
            "running": "running",
            "done": "done",
        }.get(thing.get("status_derived"), "running")
        first_at = next((s.get("at") for s in thing.get("steps", []) if s.get("at")), None)
        last_at = next((s.get("at") for s in reversed(thing.get("steps", [])) if s.get("at")), None)
        created = parse_at(first_at, CLOCK) if first_at else CLOCK
        return scrub(
            {
                "id": thing["id"],
                "title": thing["title"],
                "status": status,
                "root_session_id": thing["steps"][0].get("session_id")
                if thing.get("steps")
                else (thing.get("sessions") or ["main"])[0],
                "created_at": iso(created),
                "started_at": first_at,
                "ended_at": last_at if status == "done" else None,
                "result": None,
                "session_ids": thing.get("sessions", []),
            }
        )

    def trace_thing_id(self, trace: dict[str, Any]) -> str:
        """A trace file is keyed by its ask id (``a502``); the contract names
        the thing it traces (``t502``)."""
        if trace.get("id") in self.things:
            return trace["id"]
        ask_id = trace.get("ask_id") or trace.get("id")
        ask = self.asks.get(ask_id)
        if ask and ask.get("thing_id"):
            return ask["thing_id"]
        shown = trace.get("shown_for_sessions") or []
        for thing in self.d["things"]:
            if any(sid in (thing.get("sessions") or []) for sid in shown):
                return thing["id"]
        return trace.get("thing_id") or trace["id"]

    def map_trace(self, trace: dict[str, Any]) -> dict[str, Any]:
        lanes = []
        for lane in trace.get("lanes", []):
            if lane.get("owner"):
                actor = self.owner_actor()
                actor["name"] = lane.get("name", "你")
            elif lane.get("agent"):
                # Worker engines (cc/codex) are worker actors, not agents.
                if lane["agent"] in self.workers:
                    actor = self.worker_actor(lane["agent"])
                else:
                    actor = self.agent_actor(lane["agent"])
            else:
                actor = self.person_actor(lane.get("id", ""), lane.get("name", lane["id"]))
            lanes.append(
                {
                    "id": lane["id"],
                    "actor": actor,
                    "subtitle": lane.get("sub") or None,
                    "initial": lane.get("initial"),
                }
            )
        steps: list[dict[str, Any]] = []

        def step_at(ev: dict[str, Any]) -> str | None:
            at_dt = hhmm_to_at(ev.get("t"), CLOCK)
            return iso(at_dt) if at_dt else None

        for ev in trace.get("events", []):
            if "handoff" in ev:
                handoff = ev["handoff"]
                steps.append(
                    {
                        "lane": handoff["from_lane"],
                        "at": step_at(ev),
                        "kind": "handoff",
                        "text": ev.get("label"),
                        "handoff_to_lane": handoff["to_lane"],
                        "handoff_label": ev.get("label"),
                        "pending": False,
                        "owner": False,
                    }
                )
                continue
            steps.append(
                {
                    "lane": ev["lane"],
                    "at": step_at(ev),
                    "kind": "tool" if ev.get("tools") else "message",
                    "text": ev.get("text"),
                    "tools": ev.get("tools", []),
                    "pending": bool(ev.get("pending_owner")),
                    "owner": bool(ev.get("owner")),
                }
            )
        # After-answer steps continue the same timeline with real clock times;
        # they stay ordered after the pending ask and are marked as such.
        base = parse_at(trace.get("at"), CLOCK).replace(hour=14, minute=23, second=0, microsecond=0)
        for index, ev in enumerate(trace.get("after_first_option", [])):
            at = step_at(ev)
            if at is None:
                at = iso(base + timedelta(seconds=index * 20))
            if "handoff" in ev:
                handoff = ev["handoff"]
                steps.append(
                    {
                        "lane": handoff["from_lane"],
                        "at": at,
                        "kind": "handoff",
                        "text": ev.get("label"),
                        "handoff_to_lane": handoff["to_lane"],
                        "handoff_label": ev.get("label"),
                        "pending": False,
                        "owner": False,
                    }
                )
            else:
                steps.append(
                    {
                        "lane": ev["lane"],
                        "at": at,
                        "kind": "tool" if ev.get("tools") else "message",
                        "text": ev.get("text"),
                        "tools": ev.get("tools", []),
                        "pending": False,
                        "owner": bool(ev.get("owner")),
                    }
                )
        return scrub({"thing_id": self.trace_thing_id(trace), "lanes": lanes, "steps": steps})

    # ---- agents / files --------------------------------------------------
    def map_agent(self, agent: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": agent["id"],
                "name": agent["name"],
                "icon": agent["icon"],
                "color": agent["color"],
                "color_label": agent.get("color_label"),
                "hue": agent.get("hue"),
                "model": agent["model"],
                "order": agent["order"],
                "is_owner_assistant": agent.get("is_owner_assistant", False),
                "description": agent.get("description_ui"),
                "dm_session_id": agent.get("dm_session_id"),
                "skills": agent.get("skills", []),
                "open_asks": sum(
                    1
                    for ask in self.d["asks"]
                    if ask["status"] == "open"
                    and self.sessions.get(ask["session_id"], {}).get("agent_id") == agent["id"]
                ),
                "busy": any(
                    s.get("agent_id") == agent["id"] and s.get("state") == "run"
                    for s in self.d["conversations"]
                ),
            }
        )

    def map_agent_file(self, agent_id: str, file_id: str) -> dict[str, Any]:
        agent = self.agents[agent_id]
        soul = agent["soul"]
        memory = agent["memory"]
        if file_id in ("agent", "soul"):
            return scrub(
                {
                    "id": "agent",
                    "path": soul["path"],
                    "kind": "soul",
                    "changed": soul.get("changed"),
                    "frontmatter": soul.get("frontmatter", {}),
                    "frontmatter_raw": soul.get("frontmatter_raw"),
                    "body_md": soul["body_md"],
                    "content": f"---\n{soul['frontmatter_raw']}\n---\n\n{soul['body_md']}\n"
                    if soul.get("frontmatter_raw")
                    else soul["body_md"],
                    "read_only": False,
                    "reviewer_change": {
                        "id": "review-change-cs-1",
                        "author": self.agent_actor("review"),
                        "at": "2026-12-16T11:04:00+08:00",
                        "summary": "评审 11:04 加了一行",
                        "added_line": "客户报错，先查上游状态和最近 1 小时的错误日志，再回客户。",
                        "commit_id": "r1ev1ew",
                    }
                    if agent_id == "cs"
                    else None,
                }
            )
        if file_id == "owner":
            return self.map_owner_profile() | {"id": "owner", "kind": "user", "read_only": False}
        if file_id == "index":
            entries = [self.map_memory_entry(e) for e in memory.get("entries", [])]
            return scrub(
                {
                    "id": "index",
                    "path": memory["index_path"],
                    "kind": "memory_index",
                    "changed": None,
                    "body_md": "\n".join(f"- [{e['id']}]({e['path']})" for e in entries),
                    "content": "\n".join(f"- {e['date_display']} {e['text']}" for e in entries),
                    "memory": None,
                    "read_only": False,
                }
            )
        if file_id.startswith("m") and file_id[1:].isdigit():
            idx = int(file_id[1:])
            entries = memory.get("entries", [])
            entry = entries[idx] if idx < len(entries) else entries[0]
            mapped = self.map_memory_entry(entry)
            body = (
                f"---\nname: {entry['id']}\ndescription: {entry['text']}\n---\n\n{entry['text']}\n"
            )
            return scrub(
                {
                    "id": file_id,
                    "path": entry["path"],
                    "kind": "memory",
                    "changed": entry.get("date_display"),
                    "frontmatter": {"name": entry["id"], "description": entry["text"]},
                    "frontmatter_raw": f"name: {entry['id']}\ndescription: {entry['text']}",
                    "body_md": body,
                    "content": body,
                    "memory": mapped,
                    "read_only": False,
                }
            )
        # Generic path under the agent dir (skills etc.).
        return scrub(
            {
                "id": file_id,
                "path": f"agents/{agent_id}/{file_id}",
                "kind": "other",
                "changed": None,
                "body_md": "",
                "content": "",
                "read_only": False,
            }
        )

    def map_memory_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": entry["id"],
                "path": entry["path"],
                "date": entry.get("date", "2026-12-16"),
                "date_display": entry.get("date_display", entry.get("date", "")),
                "text": entry["text"],
                "source": entry.get("source"),
            }
        )

    def map_owner_profile(self) -> dict[str, Any]:
        user_md = self.d["owner"]["user_md"]
        return scrub(
            {
                "path": user_md["path"],
                "changed": user_md["changed"],
                "body_md": user_md["body_md"],
            }
        )

    def agent_file_tree(self, agent_id: str) -> dict[str, Any]:
        agent = self.agents[agent_id]
        soul = agent["soul"]
        memory = agent["memory"]
        root: list[dict[str, Any]] = [
            {
                "name": "USER.md",
                "path": "USER.md",
                "type": "file",
                "note": "所有助手共用",
            },
            {
                "name": agent_id,
                "path": f"agents/{agent_id}",
                "type": "dir",
                "children": [
                    {
                        "name": "SOUL.md",
                        "path": soul["path"],
                        "type": "file",
                        "note": soul.get("changed"),
                    },
                    {
                        "name": "memory",
                        "path": memory["dir"].rstrip("/"),
                        "type": "dir",
                        "children": [
                            {
                                "name": "MEMORY.md",
                                "path": memory["index_path"],
                                "type": "file",
                                "note": f"{memory['total_count']} 条",
                            }
                        ]
                        + [
                            {
                                "name": Path(e["path"]).name,
                                "path": e["path"],
                                "type": "file",
                                "note": e.get("date_display"),
                            }
                            for e in memory.get("entries", [])
                        ],
                    },
                ],
            },
        ]
        if agent.get("skills"):
            root[1]["children"].append(
                {
                    "name": "skills",
                    "path": f"agents/{agent_id}/skills",
                    "type": "dir",
                    "children": [
                        {"name": sid, "path": f"agents/{agent_id}/skills/{sid}", "type": "dir"}
                        for sid in agent["skills"]
                    ],
                }
            )
        return scrub({"tree": root, "files": []})

    # ---- projects / repo -------------------------------------------------
    def map_project(self, project: dict[str, Any], detail: bool = False) -> dict[str, Any]:
        machine = self.machines.get(project["machine_id"], {})
        out: dict[str, Any] = {
            "id": project["id"],
            "machine_id": project["machine_id"],
            "machine_name": machine.get("name"),
            "path": project.get("path"),
            "remote_url": None,
            "default_branch": "main",
            "check_command": project.get("check_command"),
            "tier": project["tier"],
            "last_active_at": None,
            "last_active_display": project.get("last_active_display"),
            "live_session_ids": project.get("live_session_ids", []),
            "idle_branch_names": project.get("idle_branch_names", []),
            "branch_count": len(project.get("idle_branch_names", []))
            + len(project.get("live_session_ids", [])),
        }
        if detail:
            branches = [
                self.map_branch(b) for b in self.d["branches"] if b["project_id"] == project["id"]
            ]
            out["branches"] = branches
            out["tree_sample"] = self.map_repo_tree(project.get("repo_tree_sample", []))
        return scrub(out)

    def map_repo_tree(self, sample: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for node in sample:
            if "f" in node:
                files = node["f"]
                if isinstance(files, list) and files and isinstance(files[0], list):
                    for entry in files:
                        name = entry[0]
                        status = entry[1] if len(entry) > 1 else None
                        result.append(
                            {
                                "name": name,
                                "path": name,
                                "type": "file",
                                "status": {"new": "added", "mod": "modified"}.get(status),
                            }
                        )
                elif isinstance(files, list):
                    for name in files:
                        result.append({"name": name, "path": name, "type": "file"})
            if "d" in node:
                children: list[dict[str, Any]] = []
                for kid in node.get("kids", []):
                    name = kid[0] if isinstance(kid, list) else kid
                    status = kid[1] if isinstance(kid, list) and len(kid) > 1 else None
                    children.append(
                        {
                            "name": name,
                            "path": f"{node['d']}/{name}",
                            "type": "file",
                            "status": {"new": "added", "mod": "modified"}.get(status),
                        }
                    )
                result.append(
                    {"name": node["d"], "path": node["d"], "type": "dir", "children": children}
                )
        return scrub(result)

    def map_branch(self, branch: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": branch["id"],
                "project_id": branch["project_id"],
                "name": branch["name"],
                "listed_as": branch["listed_as"],
                "session_ids": branch.get("session_ids", []),
                "changes": self.map_change(branch["changes"]) if branch.get("changes") else None,
                "last_active_at": None,
                "last_active_display": branch.get("last_active_display"),
                "pr_id": branch.get("pr_id"),
                "worktree_path": branch["worktree_path"],
                "ahead": None,
                "behind": None,
                "dirty": False,
            }
        )

    def map_diff(self, diff: dict[str, Any]) -> dict[str, Any]:
        files = []
        for f in diff.get("files", []):
            hunks = [
                {"type": line["type"], "text": line["text"]} for line in f.get("hunk_lines", [])
            ]
            files.append(
                {
                    "path": f["path"],
                    "added": f["added"],
                    "removed": f["removed"],
                    "status": "modified",
                    "hunks": hunks,
                }
            )
        return scrub(
            {
                "base": "main",
                "head": diff.get("branch_id", "").split("/")[-1],
                "added": sum(f["added"] for f in files),
                "removed": sum(f["removed"] for f in files),
                "files": files,
            }
        )

    def map_file_content(self, excerpt: dict[str, Any]) -> dict[str, Any]:
        lines = excerpt.get("lines", [])
        content = "\n".join(line["text"] for line in lines)
        return scrub(
            {
                "path": excerpt["path"],
                "content": content,
                "language": "python" if excerpt["path"].endswith(".py") else None,
                "lines": lines,
                "changed_lines": [line["n"] for line in lines if line.get("changed")],
                "sha256": hashlib.sha256(content.encode()).hexdigest(),
            }
        )

    # ---- plugins / market ------------------------------------------------
    @staticmethod
    def page_copy(plugin: dict[str, Any]) -> dict[str, Any]:
        return {
            "service": plugin["service"],
            **{key: plugin[key] for key in ("examples", "abilities", "limits")},
        }

    def map_plugin(self, plugin: dict[str, Any], detail: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": plugin["id"],
            "kind": KIND_CODES.get(plugin["kind"], "capability"),
            "icon": plugin.get("icon", "plug"),
            "name": plugin["name"],
            "sub": plugin.get("sub", ""),
            "desc": plugin.get("desc", ""),
            "enabled": plugin.get("enabled", True),
            "bundled": plugin.get("bundled", False),
            "builtin": plugin.get("builtin", False),
            "error": plugin.get("error", False),
            "version": plugin.get("version"),
            "update": plugin.get("update"),
            "source": plugin.get("source"),
            "source_commit": plugin.get("source_commit"),
            "channel": plugin.get("channel"),
            "overview_card_id": plugin.get("overview_card_id"),
            "has_settings": bool(plugin.get("sections")),
            **self.page_copy(plugin),
        }
        if detail:
            out["sections"] = plugin.get("sections", [])
            if plugin.get("channel"):
                out["routes"] = [
                    self.map_binding(b)
                    for b in self.d["bindings"]
                    if b["channel"] == plugin["channel"]
                ]
            if plugin["id"] in self.workers:
                out["worker"] = self.map_worker(self.workers[plugin["id"]])
            out["installs"] = self.plugin_installs(plugin["id"])
        return scrub(out)

    def plugin_installs(self, worker_id: str) -> list[dict[str, Any]]:
        installs = []
        for machine in self.d["machines"]:
            if worker_id == "cc":
                installs.append(
                    {
                        "worker_id": worker_id,
                        "machine_id": machine["id"],
                        "name": self.workers["cc"]["name"],
                        "version": "2.1.4",
                        "state": "installed",
                        "status_text": "能用",
                        "logged_in": True,
                        "latest_version": "2.1.5",
                    }
                )
            elif worker_id == "codex":
                state = "installed" if machine["id"] == "dev" else "missing"
                installs.append(
                    {
                        "worker_id": worker_id,
                        "machine_id": machine["id"],
                        "name": "Codex",
                        "version": "0.71.0" if machine["id"] == "dev" else None,
                        "state": state,
                        "status_text": "能用" if machine["id"] == "dev" else "没装",
                        "logged_in": machine["id"] == "dev",
                        "latest_version": None,
                    }
                )
        return scrub(installs)

    def map_worker(self, worker: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": worker["id"],
                "name": worker["name"],
                "icon": worker.get("icon"),
                "default_model": worker["default_model"],
                "default_effort": EFFORT_CODES.get(worker.get("default_effort") or ""),
                "models": worker["models"],
                "enabled": True,
                "plugin_id": worker.get("plugin_id", worker["id"]),
                "canned_reply": worker.get("canned_reply"),
            }
        )

    def map_binding(self, binding: dict[str, Any]) -> dict[str, Any]:
        wake = binding.get("wake_mode")
        return scrub(
            {
                "id": binding["id"],
                "channel": binding["channel"],
                "match": binding["match"],
                "match_type": binding["match_type"],
                "agent_id": binding["agent_id"],
                "wake_mode": {"每条都看": "every_message", "@ 它": "mention"}.get(wake)
                if wake
                else None,
                "session_ids": binding.get("session_ids", []),
                "allowlist_size": binding.get("allowlist_size"),
                "enabled": True,
            }
        )

    def map_market_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": entry["id"],
                "kind": KIND_CODES.get(entry["kind"], "capability"),
                "icon": entry.get("icon"),
                "name": entry["name"],
                "desc": entry["desc"],
                "source": entry["source"],
                "version": entry["version"],
                "source_commit": entry["source_commit"],
                "needs_after_install": entry.get("needs_after_install", []),
                "gives": entry.get("gives", []),
                **self.page_copy(entry),
                "overview_card_on_install": None,
                "installed": any(p["id"] == entry["id"] for p in self.d["plugins_installed"]),
            }
        )

    # ---- cards -----------------------------------------------------------
    def shape_rows(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {"type": "rows", "rows": rows}

    def map_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """Map the prototype's short row keys to the canonical Row shape."""
        mapped: dict[str, Any] = {"text": row.get("t")}
        if row.get("sub") is not None:
            mapped["sub"] = row["sub"]
        if row.get("r") is not None:
            mapped["aside"] = row["r"]
        # Numeric trailing values travel as numbers; the shell formats them.
        if row.get("value") is not None:
            mapped["value"] = row["value"]
        opens = row.get("opens")
        if opens:
            if opens.get("session_id"):
                mapped["href"] = f"session:{opens['session_id']}"
            elif opens.get("pane"):
                mapped["href"] = (
                    f"pane:{opens['pane'].get('session_id')}:{opens['pane'].get('tab')}"
                )
        elif row.get("go") is not None:
            mapped["href"] = row["go"]
        return mapped

    def map_cards(self) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        plugin_names = {p["id"]: p["name"] for p in self.d["plugins_installed"]}
        usage = self.d["usage"]
        cards.append(
            {
                "descriptor": {"id": "usage", "title": "用量", "kind": "metric"},
                "data": self.shape_rows(
                    [
                        self.map_row(
                            {
                                "t": m["model"],
                                "r": f"{m['wan']} 万",
                                "value": m.get("tokens", m["wan"] * 10000),
                                "sub": m["used_by_label"],
                            }
                        )
                        for m in usage["today_by_model"]
                    ]
                ),
            }
        )
        cards.append(
            {
                "descriptor": {"id": "conv", "title": "对话", "kind": "metric"},
                "data": self.shape_rows(
                    [
                        self.map_row(
                            {
                                "t": self.actor_for_id(c["agent_or_worker"])["name"],
                                "r": str(c["count"]),
                                "value": c["count"],
                                "sub": c["sub"],
                            }
                        )
                        for c in self.d["overview"]["conversations_today"]
                    ]
                ),
            }
        )
        for card in self.d["overview"]["cards"]:
            if card["id"] in ("usage", "conv"):
                continue
            rows = [self.map_row(row) for row in card.get("rows", [])]
            plugin_id = card.get("by_plugin")
            descriptor: dict[str, Any] = {
                "id": card["id"],
                "title": card["title"],
                "plugin_id": plugin_id,
                "kind": "plugin",
            }
            if plugin_id:
                descriptor["plugin_name"] = plugin_names.get(plugin_id, plugin_id)
            cards.append({"descriptor": descriptor, "data": self.shape_rows(rows)})
        return scrub(cards)

    def worker_event_records(self) -> list[dict[str, Any]]:
        """Raw worker-event log as ``WorkerEventRecord`` wrappers.

        The prototype's short/legacy fields (``status``, flat ``question``/
        ``options``, structured ``report``) are projected onto the canonical
        ``WorkerEvent`` schema; ``seq``/``at`` stay on the record.
        """
        ended_event = next(
            ev for ev in self.d["worker_sessions"][0]["events"] if ev.get("kind") == "ended"
        )
        report = ended_event["report"]
        final_text = "\n".join(f"- **{item['label']}**：{item['text']}" for item in report)

        def record(seq: int, at: str, event: dict[str, Any]) -> dict[str, Any]:
            return {"seq": seq, "at": at, "event": event}

        return scrub(
            [
                record(
                    1,
                    "2026-12-16T14:08:00+08:00",
                    {"type": "said", "text": "先看转发层是怎么重试的。"},
                ),
                record(
                    2,
                    "2026-12-16T14:08:30+08:00",
                    {
                        "type": "tool",
                        "phase": "end",
                        "call_id": "call-read-forward",
                        "name": "Read",
                        "arg": {"path": "relay/forward.py"},
                        "result": "214 行",
                        "is_error": False,
                    },
                ),
                record(
                    3,
                    "2026-12-16T14:09:05+08:00",
                    {"type": "thought", "text": "超时后直接 continue，没有等待，需要指数退避。"},
                ),
                record(
                    4,
                    "2026-12-16T14:10:00+08:00",
                    {
                        "type": "usage",
                        "model": "claude-opus-5-5",
                        "input_tokens": 18420,
                        "output_tokens": 2310,
                        "cache_read_tokens": 4200,
                    },
                ),
                record(
                    5,
                    "2026-12-16T14:20:00+08:00",
                    {
                        "type": "asked",
                        "ask_id": "a502",
                        "kind": "question",
                        "questions": [
                            {
                                "question": "合并 PR #41 并部署？",
                                "options": [{"label": "合并并部署"}, {"label": "先不合"}],
                            }
                        ],
                    },
                ),
                record(
                    6,
                    "2026-12-16T14:21:00+08:00",
                    {"type": "ended", "final_text": final_text, "exit_code": 0},
                ),
            ]
        )

    def actor_for_id(self, id_: str) -> dict[str, Any]:
        if id_ in self.agents:
            return self.agent_actor(id_)
        if id_ in self.workers:
            return self.worker_actor(id_)
        return self.actor("system", id_, id_)

    # ---- tree / overview -------------------------------------------------
    def map_tree(self) -> dict[str, Any]:
        agent_blocks = []
        for agent in self.d["agents"]:
            aid = agent["id"]
            dm = None
            sessions = []
            scheduled = []
            for conv in self.d["conversations"]:
                if conv.get("agent_id") != aid:
                    continue
                if self.place(conv)["kind"] == "job":
                    scheduled.append(self.tree_session(conv))
                    continue
                if conv["id"] == agent.get("dm_session_id"):
                    dm = self.tree_session(conv)
                    continue
                sessions.append(self.tree_session(conv))
            worker_sessions = []
            for ws in self.d["worker_sessions"]:
                parent = self.sessions.get(ws.get("parent_session_id", ""))
                if parent and parent.get("agent_id") == aid:
                    worker_sessions.append(self.tree_session(ws))
            agent_blocks.append(
                {
                    "agent": self.map_agent(agent),
                    "sessions": sessions,
                    "worker_sessions": worker_sessions,
                    "scheduled_sessions": scheduled,
                    "open_asks": self.map_agent(agent)["open_asks"],
                    "busy": any(s["status"] == "running" for s in sessions + worker_sessions),
                    "dm": dm,
                    "dm_unread": agent.get("dm_session_id") in DEMO_UNREAD,
                    "overflow_count": max(0, len(sessions) - 3),
                }
            )
        projects = []
        for project in self.d["projects"]:
            branches = [
                self.tree_branch(b) for b in self.d["branches"] if b["project_id"] == project["id"]
            ]
            projects.append(
                {
                    "project": self.map_project(project),
                    "branches": branches,
                    "idle_count": sum(1 for b in branches if b["listed_as"] == "idle"),
                    "open_asks": 0,
                }
            )
        quiet = [self.map_project(p) for p in self.d["projects"] if p["tier"] == "quiet"]
        return scrub(
            {
                "agents": agent_blocks,
                "projects": projects,
                "quiet_projects": quiet,
                "plugin_error": any(p.get("error") for p in self.d["plugins_installed"]),
                "open_ask_count": len([a for a in self.d["asks"] if a["status"] == "open"]),
            }
        )

    def tree_session(self, session: dict[str, Any]) -> dict[str, Any]:
        mapped = self.map_session(session)
        own_terminal = session.get("started_by") == "owner_in_terminal"
        updated = mapped.get("updated_at")
        return {
            "id": session["id"],
            "title": session["title"],
            "kind": mapped["kind"],
            "status": mapped["status"],
            "state_text": session.get("state_text"),
            "channel": session.get("channel"),
            "is_group": bool(session.get("is_group")),
            "icon": None,
            # Raw values first; the display-only label stays for older clients.
            "updated_at": updated,
            "time_label": session.get("time_display"),
            "today": mapped["today"],
            "open_asks": len(mapped["open_asks"]),
            "worker": session.get("worker"),
            "branch": session.get("branch"),
            "now": session.get("now"),
            "own_terminal": own_terminal,
            "trigger": session.get("trigger"),
            "changes": mapped.get("changes"),
            "unread": mapped["unread"],
        }

    def tree_branch(self, branch: dict[str, Any]) -> dict[str, Any]:
        session_ids = branch.get("session_ids") or []
        # A live branch shows its active (first) session; an idle branch
        # references its last (most recent) session.
        session_id = (
            session_ids[0]
            if branch.get("listed_as") == "live"
            else (session_ids[-1] if session_ids else None)
        )
        session = self.sessions.get(session_id) if session_id else None
        last_active = None
        if session is not None and session.get("time_at"):
            last_active = iso(parse_at(session["time_at"], CLOCK))
        out: dict[str, Any] = {
            "id": branch["id"],
            "name": branch["name"],
            # The workspace's first run names it until the owner does.
            "title": self.sessions[session_ids[0]]["title"] if session_ids else None,
            "listed_as": branch["listed_as"],
            "session": self.tree_session(session) if session else None,
            "changes": self.map_change(branch["changes"]) if branch.get("changes") else None,
            "age_label": branch.get("last_active_display"),
            "last_active_at": last_active,
            "open_asks": 0,
        }
        return scrub(out)

    def map_overview(self) -> dict[str, Any]:
        ov = self.d["overview"]
        figures = [
            {
                "key": f["key"],
                "label": f["label"],
                "value": f.get("value") or f.get("value_wan"),
                "unit": "万" if f.get("key") == "tokens" else None,
            }
            for f in ov["figures"]
        ]
        running = []
        for sid in ov["figures"][1].get("session_ids", []):
            session = self.sessions[sid]
            thing = self.things.get(session.get("thing_id", ""))
            chain = []
            if thing:
                seen = set()
                for step in thing["steps"]:
                    actor = self.thing_step_actor(step)
                    if actor["id"] not in seen:
                        chain.append(actor)
                        seen.add(actor["id"])
            running.append(
                {
                    "session": self.map_session(session),
                    "title": thing["title"] if thing else session["title"],
                    "thing_id": session.get("thing_id"),
                    "chain": chain,
                }
            )
        done = [self.map_done(row) for row in self.d["done_log"]]
        return scrub(
            {
                "day": "2026-12-16",
                "figures": figures,
                "open_asks": [self.map_ask(a) for a in self.d["asks"] if a["status"] == "open"],
                "running": running,
                "done_today": [d for d in done if d["day"] == "today"],
                "done_yesterday": [d for d in done if d["day"] == "yesterday"],
                "conversations_today": [
                    {
                        "actor": self.actor_for_id(c["agent_or_worker"]),
                        "count": c["count"],
                        "sub": c["sub"],
                    }
                    for c in ov["conversations_today"]
                ],
            }
        )

    def thing_step_actor(self, step: dict[str, Any]) -> dict[str, Any]:
        raw = step.get("actor", {})
        kind = raw.get("type", "system")
        if kind == "owner":
            return self.owner_actor()
        if kind == "person":
            return self.person_actor(raw.get("id", ""), raw.get("name", ""))
        if kind == "agent":
            return self.agent_actor(raw.get("id", "main"))
        if kind == "worker":
            return self.worker_actor(raw.get("id", "cc"))
        return self.actor("system", raw.get("id", kind), raw.get("name", kind))

    def map_done(self, row: dict[str, Any]) -> dict[str, Any]:
        return scrub(
            {
                "id": row["id"],
                "title": row["title"],
                "actor": self.actor_for_id(row["agent_or_worker"]),
                "result": row["result"],
                "at": row.get("at") or iso(CLOCK),
                "day": "today" if row.get("day") == "今天" else "yesterday",
                "session_id": row.get("session_id"),
            }
        )

    # ---- usage / settings / misc ----------------------------------------
    def map_usage(self) -> dict[str, Any]:
        u = self.d["usage"]
        return scrub(
            {
                "unit": "tokens",
                "by_day": u["by_day"],
                "today_by_agent": [
                    {
                        "actor": self.actor_for_id(r["agent_or_worker"]),
                        "wan": r["wan"],
                        "tokens": r["wan"] * 10000,
                    }
                    for r in u["today_by_agent"]
                ],
                "today_by_model": [
                    {
                        "model": r["model"],
                        "used_by_label": r["used_by_label"],
                        "wan": r["wan"],
                        "tokens": r["wan"] * 10000,
                    }
                    for r in u["today_by_model"]
                ],
                "today_by_thing": [
                    {
                        "label": r["label"],
                        "session_id": r.get("session_id"),
                        "thing_id": r.get("thing_id"),
                        "wan": r["wan"],
                        "tokens": r["wan"] * 10000,
                    }
                    for r in u["today_by_thing"]
                ],
                "today_rest_tokens": u["today_rest_derived"] * 10000,
                "week_total_tokens": u["week_total_derived"] * 10000,
            }
        )

    def map_machine(self, machine: dict[str, Any]) -> dict[str, Any]:
        project_count = sum(1 for p in self.d["projects"] if p["machine_id"] == machine["id"])
        return scrub(
            {
                "id": machine["id"],
                "name": machine["name"],
                "is_main": machine["is_main"],
                "status": "online" if machine.get("status") == "连着" else "offline",
                "status_text": machine.get("status"),
                "service_version": machine.get("service_version_displayed"),
                "projects_root": machine["projects_root"],
                "project_count": project_count,
                "os": "Linux" if machine["is_main"] else "macOS",
                "heartbeat_at": iso(CLOCK),
                "workers": [
                    i
                    for plugin in ("cc", "codex")
                    for i in self.plugin_installs(plugin)
                    if i["machine_id"] == machine["id"]
                ]
                + [
                    {
                        "worker_id": "noeta",
                        "machine_id": machine["id"],
                        "name": "noeta",
                        "version": "1.3.0",
                        "state": "installed",
                        "status_text": "自带",
                        "logged_in": True,
                        "latest_version": None,
                    }
                ],
            }
        )

    # ---- output ----------------------------------------------------------
    def write(self, operation_id: str, body: Any, status: int = 200) -> None:
        name = f"{operation_id}.json"
        (EXAMPLES_DIR / name).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
        self.manifest.append({"file": name, "operationId": operation_id, "status": str(status)})

    def write_variant(self, operation_id: str, variant: str, body: Any, status: int = 200) -> None:
        name = f"{operation_id}__{variant}.json"
        (EXAMPLES_DIR / name).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
        self.manifest.append({"file": name, "operationId": operation_id, "status": str(status)})


BRANCH_PANELS = (
    {"id": "changes", "title": "改动", "icon": "diff", "plugin_id": "branch_panels"},
    {"id": "files", "title": "文件", "icon": "doc", "plugin_id": "branch_panels"},
    {"id": "pr", "title": "PR", "icon": "gh", "plugin_id": "github_prs"},
)
FILE_MARKS = {"modified": "modified", "added": "new", "new": "new", "deleted": "deleted"}
CHECK_TEXT = {"passed": "过了", "failed": "没过", "running": "在跑", "pending": "在跑"}


def without_plugin(descriptor: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in descriptor.items() if k != "plugin_id"}


def diff_shape(diff: dict[str, Any]) -> dict[str, Any]:
    """A ``Diff`` shape (what branch_panels returns) from the built-in diff."""
    files = []
    for f in diff["files"]:
        path = f["path"]
        head = [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}"]
        files.append(
            {
                "path": path,
                "old_path": "",
                "additions": f.get("added") or 0,
                "deletions": f.get("removed") or 0,
                "patch": "\n".join([*head, *(h["text"] for h in f["hunks"])]) + "\n",
            }
        )
    return {"type": "diff", "files": files, "base": diff["base"], "head": diff["head"]}


def file_node(node: dict[str, Any]) -> dict[str, Any]:
    out = {
        "name": node["name"],
        "path": node.get("path") or node["name"],
        "is_dir": node["type"] == "dir",
        "mark": FILE_MARKS.get(node.get("status") or "", ""),
    }
    if node["type"] == "dir":
        out["children"] = [file_node(c) for c in node.get("children") or []]
    return out


def pr_rows(pr: dict[str, Any]) -> dict[str, Any]:
    """The ``Rows`` github_prs's PR panel returns for an open PR."""
    rows = [
        {"text": "状态", "sub": "", "aside": "开着", "href": pr["url"]},
        {"text": f"{pr['head']} → {pr['base']}", "sub": "", "aside": "", "href": ""},
        {"text": "评审", "sub": "", "aside": "通过了", "href": ""},
    ]
    for check in pr["checks"]:
        if check["name"] != "评审":
            rows.append(
                {
                    "text": check["name"],
                    "sub": "CI",
                    "aside": CHECK_TEXT[check["state"]],
                    "href": "",
                }
            )
    return {"type": "rows", "title": f"#{pr['number']} {pr['title']}", "rows": rows}


#: What the demo's message schedules say to their agent.
#: The 添加项目 dialog: what a scan of the machine finds and what adding one returns.
NEW_PROJECT = {
    "id": "quota-bot",
    "machine_id": "dev",
    "machine_name": "开发机",
    "path": "/home/owner/code/quota-bot",
    "remote_url": None,
    "default_branch": "main",
    "check_command": None,
    "tier": "active",
    "last_active_at": None,
    "last_active_display": None,
    "live_session_ids": [],
    "idle_branch_names": [],
    "branch_count": 0,
}
SCANNED_REPOS = [
    {
        "path": f"/home/owner/{parent}/{name}",
        "name": name,
        "parent": f"~/{parent}",
        "last_commit_at": last_commit_at,
        "machine_id": "dev",
    }
    for parent, name, last_commit_at in (
        ("code", "quota-bot", "2026-12-15T21:10:00+08:00"),
        ("scratch", "relay-bench", "2026-10-02T11:40:00+08:00"),
        ("tmp", "empty-repo", None),
    )
]
SCHEDULE_MESSAGES = {
    "sch-duty-tickets": "看一下值班群今天的工单，要我处理的列出来。",
    "sch-weekly-review": "看一遍这周的对话，该改的说明和记忆提出来。",
    "sch-relaydesk-daily": "写今天的 relaydesk 日报：用户问了什么、出了什么问题、还有什么没回。",
}
SCHEDULE_JOBS = {"sch-morning-brief": "brief", "sch-worth-reading": "worth_reading"}


def schedule_action(s: dict[str, Any]) -> dict[str, Any]:
    plugin = s.get("brought_by_plugin")
    if s["id"] == "sch-memory-tidy":
        return {"kind": "job", "plugin_id": "memory_tidy", "job": "tidy"}
    if plugin:
        return {"kind": "job", "plugin_id": plugin, "job": SCHEDULE_JOBS.get(s["id"], s["id"])}
    return {
        "kind": "message",
        "message": SCHEDULE_MESSAGES.get(s["id"], s["title"]),
        "plugin_id": None,
    }


def build() -> None:
    demo = json.loads(DEMO_PATH.read_text())
    b = Builder(demo)
    EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    for old in EXAMPLES_DIR.glob("*.json"):
        old.unlink()
    live_dir = EXAMPLES_DIR / "live"
    live_dir.mkdir(exist_ok=True)
    for old in live_dir.glob("*.json"):
        old.unlink()

    # Auth / meta
    b.write("getAuthSession", {"authenticated": True, "owner": b.owner_actor()})
    b.write("getHealth", {"ok": True})

    # Tree / overview / search
    b.write("getTree", b.map_tree())
    b.write("getOverview", b.map_overview())
    b.write(
        "getSearch",
        {
            "query": "",
            "groups": [
                {
                    "kind": "ask",
                    "label": "等你",
                    "items": [
                        {
                            "id": a["id"],
                            "title": a["title"],
                            "subtitle": a["question"],
                            "icon": "inbox",
                            "state": "waiting",
                            "action": f"ask:{a['id']}",
                        }
                        for a in demo["asks"]
                    ],
                },
                {
                    "kind": "session",
                    "label": "对话/分支",
                    "items": [
                        {
                            "id": s["id"],
                            "title": s["title"],
                            "subtitle": s.get("time_display"),
                            "state": b.status_code(s.get("state", "idle")),
                            "action": f"session:{s['id']}",
                        }
                        for s in demo["conversations"] + demo["worker_sessions"]
                        if not s.get("old_search_only")
                    ],
                },
                {
                    "kind": "agent",
                    "label": "助手",
                    "items": [
                        {
                            "id": a["id"],
                            "title": a["name"],
                            "subtitle": a["model"],
                            "icon": a["icon"],
                            "action": f"agent:{a['id']}",
                        }
                        for a in demo["agents"]
                    ],
                },
            ],
        },
    )
    b.write_variant(
        "getSearch",
        "q-502",
        {
            "query": "502",
            "groups": [
                {
                    "kind": "session",
                    "label": "对话/分支",
                    "items": [
                        {
                            "id": "cs-group",
                            "title": "群「relaydesk 用户群」",
                            "subtitle": "调用一直报 502",
                            "state": "waiting",
                            "action": "session:cs-group",
                        },
                        {
                            "id": "w502",
                            "title": "fix-502",
                            "subtitle": "Claude Code",
                            "state": "waiting",
                            "action": "session:w502",
                        },
                    ],
                }
            ],
        },
    )

    # Agents
    agents = [b.map_agent(a) for a in demo["agents"]]
    b.write("listAgents", {"items": agents})
    for agent in demo["agents"]:
        aid = agent["id"]
        detail = dict(b.map_agent(agent))
        detail["soul"] = b.map_agent_file(aid, "agent")
        detail["memory"] = {
            "total_count": agent["memory"]["total_count"],
            "entries": [b.map_memory_entry(e) for e in agent["memory"]["entries"]],
        }
        b.write_variant("getAgent", aid, detail)
        b.write_variant("listAgentFiles", aid, b.agent_file_tree(aid))
        b.write_variant("getAgentThings", aid, b.agent_things(aid))
        if aid == "cs":
            b.write("getAgent", detail)
            b.write("listAgentFiles", b.agent_file_tree("cs"))
            b.write("getAgentThings", b.agent_things("cs"))
    b.write("getAgentFile", b.map_agent_file("cs", "agent"))
    b.write_variant("getAgentFile", "cs-index", b.map_agent_file("cs", "index"))
    b.write_variant("getAgentFile", "cs-m0", b.map_agent_file("cs", "m0"))
    b.write_variant("getAgentFile", "owner", b.map_agent_file("cs", "owner"))
    b.write("listAgentFileHistory", b.file_history("cs"))
    b.write("getAgentFileCommit", b.file_commit("cs"))
    b.write("getOwnerProfile", b.map_owner_profile())

    # Workers / models
    b.write("listWorkers", {"items": [b.map_worker(w) for w in demo["workers"]]})
    b.write("getModels", b.models_config())
    b.write("listProviders", {"items": [b.map_provider(p) for p in demo["models"]["providers"]]})

    # Machines
    b.write("listMachines", {"items": [b.map_machine(m) for m in demo["machines"]]})
    b.write("getMachine", b.map_machine(demo["machines"][0]))
    b.write(
        "createMachine",
        {
            **b.map_machine(demo["machines"][0]),
            "join_token": "k7f2-9qxd",
            "join_command": "curl -fsSL http://prakta.example:7800/join | sh -s -- k7f2-9qxd",
        },
        201,
    )
    b.write(
        "installWorkerOnMachine",
        {
            "worker_id": "codex",
            "machine_id": "mac",
            "name": "Codex",
            "version": None,
            "state": "installing",
            "status_text": "装着…",
            "logged_in": False,
            "latest_version": None,
        },
        202,
    )
    b.write(
        "upgradeWorkerOnMachine",
        {
            "worker_id": "cc",
            "machine_id": "dev",
            "name": "Claude Code",
            "version": "2.1.5",
            "state": "installed",
            "status_text": "能用",
            "logged_in": True,
            "latest_version": "2.1.5",
        },
    )

    # Projects / branches
    b.write("listProjects", {"items": [b.map_project(p) for p in demo["projects"]]})
    b.write("createProject", NEW_PROJECT, 201)
    b.write("scanProjectRepos", {"items": SCANNED_REPOS})
    b.write("getProject", b.map_project(demo["projects"][0], detail=True))
    for project in demo["projects"]:
        b.write_variant("getProject", project["id"], b.map_project(project, detail=True))
    b.write(
        "listBranches",
        {"items": [b.map_branch(x) for x in demo["branches"] if x["project_id"] == "relaydesk"]},
    )
    b.write("getBranchDiff", b.map_diff(demo["repo_content"]["diffs"][0]))
    b.write(
        "listBranchFiles",
        {
            "root": "~/.prakta/worktrees/relaydesk-fb96/fix-502",
            "tree": b.map_repo_tree(demo["projects"][0]["repo_tree_sample"]),
        },
    )
    b.write("getBranchFile", b.map_file_content(demo["repo_content"]["file_excerpts"][1]))

    # Sessions
    session_ids = [s["id"] for s in demo["conversations"]] + [
        w["id"] for w in demo["worker_sessions"]
    ]
    b.write("listSessions", {"items": [b.map_session(b.sessions[sid]) for sid in session_ids]})
    canonical_session = "w502"
    b.write("getSession", b.map_session(b.sessions[canonical_session]))
    # The assistant's DM after a turn: its last prompt against a 128K window.
    b.write(
        "getSessionContext",
        {"model": "deepseek-v4.1-flash", "input_tokens": 43_520, "context_window": 128_000},
    )
    for sid in session_ids:
        b.write_variant("getSession", sid, b.map_session(b.sessions[sid]))
        entries = b.entries_for(sid)
        page = {"items": entries, "next_cursor": None, "prev_cursor": None}
        b.write_variant("listSessionEntries", sid, page)
    b.write(
        "listSessionEntries",
        {"items": b.entries_for("w502"), "next_cursor": None, "prev_cursor": None},
    )
    # Owner DM sessions the tree names (`dm-<agent>`); they may not carry
    # messages in the seed but must exist as first-class sessions.
    for agent in demo["agents"]:
        dm_id = agent.get("dm_session_id") or f"dm-{agent['id']}"
        if dm_id in b.sessions:
            continue
        dm = {
            "id": dm_id,
            "title": agent["name"],
            "agent_id": agent["id"],
            "state": "idle",
            "channel": "web",
            "is_group": False,
            "today": True,
            "time_at": "2026-12-16T09:00:00+08:00",
        }
        b.sessions[dm_id] = dm
        b.write_variant("getSession", dm_id, b.map_session(dm))
        b.write_variant(
            "listSessionEntries", dm_id, {"items": [], "next_cursor": None, "prev_cursor": None}
        )
    # A paged middle slice documents the before/after cursors.
    w_entries = b.entries_for("w502")
    if len(w_entries) >= 4:
        middle = w_entries[1:4]
        b.write_variant(
            "listSessionEntries",
            "w502-page",
            {
                "items": middle,
                "next_cursor": str(middle[-1]["seq"])
                if middle[-1]["seq"] < w_entries[-1]["seq"]
                else None,
                "prev_cursor": str(middle[0]["seq"])
                if middle[0]["seq"] > w_entries[0]["seq"]
                else None,
            },
        )
    b.write("listSessionWorkerEvents", {"items": b.worker_event_records()})
    edits = next(e for e in w_entries if e["kind"] == "tool" and e["tools"][0]["name"] == "Edit")
    b.write("getSessionToolCall", edits["tools"][0])
    for diff in demo["repo_content"]["diffs"]:
        b.write_variant("getSessionDiff", diff["session_id"], b.map_diff(diff))
    b.write("getSessionDiff", b.map_diff(demo["repo_content"]["diffs"][0]))
    b.write("getSessionFile", b.map_file_content(demo["repo_content"]["file_excerpts"][1]))
    b.write("getSessionPreview", b.preview_for("w502"))
    b.write(
        "getSessionTrace",
        {
            "thing": b.map_thing(b.things["t502"]),
            "trace": b.map_trace(demo["traces"][0]),
            "raw_entries": b.entries_for("cs-group"),
        },
    )
    b.write_variant(
        "getSessionTrace",
        "work-jia",
        {
            "thing": b.map_thing(b.things["tjia"]),
            "trace": b.map_trace(demo["traces"][1]),
            "raw_entries": b.entries_for("work-jia"),
        },
    )
    b.write_variant(
        "getSessionTrace",
        "rv-week",
        {
            "thing": b.map_thing(b.things["trule"]),
            "trace": b.map_trace(demo["traces"][2]),
            "raw_entries": b.entries_for("rv-week"),
        },
    )
    b.write_variant(
        "getSessionTrace",
        "wrewrite",
        {
            "thing": b.map_thing(b.things["trewrite"]),
            "trace": {"thing_id": "trewrite", "lanes": [], "steps": []},
            "raw_entries": b.entries_for("wrewrite"),
        },
    )
    b.write(
        "getSessionPanel",
        {
            "id": "custom-panel",
            "title": "自定义面板",
            "data": {"type": "markdown", "text": "## 面板\n插件交回的 Markdown。"},
        },
    )
    # The bundled plugins' branch panels (branch_panels, github_prs) for fix-502.
    b.write("listSessionPanels", {"items": [dict(p) for p in BRANCH_PANELS]})
    panel = {p["id"]: p for p in BRANCH_PANELS}
    w502_diff = next(d for d in demo["repo_content"]["diffs"] if d["session_id"] == "w502")
    b.write_variant(
        "getSessionPanel",
        "w502-changes",
        {**without_plugin(panel["changes"]), "data": diff_shape(b.map_diff(w502_diff))},
    )
    tree = b.map_repo_tree(demo["projects"][0]["repo_tree_sample"])
    b.write_variant(
        "getSessionPanel",
        "w502-files",
        {
            **without_plugin(panel["files"]),
            "data": {
                "type": "file_tree",
                "root": "~/.prakta/worktrees/relaydesk-fb96/fix-502",
                "nodes": [file_node(n) for n in tree],
            },
        },
    )
    b.write_variant(
        "getSessionPanel",
        "w502-pr",
        {**without_plugin(panel["pr"]), "data": pr_rows(b.pr_for("w502"))},
    )

    # Asks / things
    b.write("listAsks", {"items": [b.map_ask(a) for a in demo["asks"]]})
    for ask in demo["asks"]:
        b.write_variant("getAsk", ask["id"], b.map_ask(ask))
    b.write("getAsk", b.map_ask(demo["asks"][0]))
    # answerAsk result: the answered ask, the follow-up entries carrying their
    # session id, and the affected session.
    answered_ask = dict(b.map_ask(demo["asks"][0]))
    answered_ask["state"] = "answered"
    answered_ask["answer"] = {
        "kind": "option",
        "option_index": 0,
        "text": "合并并部署",
        "at": "2026-12-16T14:23:00+08:00",
        "by": b.owner_actor(),
    }
    answered_ask["answered_at"] = "2026-12-16T14:23:00+08:00"
    follow_entries = [{**e, "session_id": "w502"} for e in b.entries_for("w502") if e["seq"] >= 12][
        :3
    ]
    b.write(
        "answerAsk",
        {
            "ask": answered_ask,
            "entries": follow_entries,
            "sessions": [b.map_session(b.sessions["w502"])],
            "thing": b.map_thing(b.things["t502"]),
        },
        200,
    )
    b.write("listThings", {"items": [b.map_thing(t) for t in demo["things"]]})
    for thing in demo["things"]:
        b.write_variant("getThing", thing["id"], b.map_thing(thing))
        b.write_variant("getThingTrace", thing["id"], b.thing_trace_for(thing["id"]))
    b.write("getThing", b.map_thing(demo["things"][0]))
    b.write("getThingTrace", b.map_trace(demo["traces"][0]))

    # Channels / bindings / people
    b.write("listChannels", {"items": [b.map_channel(c) for c in demo["channels"]]})
    b.write("listBindings", {"items": [b.map_binding(x) for x in demo["bindings"]]})
    b.write("listUnboundChats", {"items": [UNBOUND_CHAT]})
    b.write("listPeople", {"items": [b.map_person(p) for p in demo["people"]]})

    # Schedules
    b.write("listSchedules", {"items": [b.map_schedule(s) for s in demo["schedules"]]})

    # Skills
    b.write("listSkills", b.skills_list())
    for skill in demo["skills"]:
        b.write_variant("getSkill", skill["id"], b.map_skill(skill))
    b.write("getSkill", b.map_skill(demo["skills"][0]))
    b.write("getSkillFile", b.skill_file("cso", "SKILL.md"))
    b.write_variant("getSkillFile", "cso-usage", b.skill_file("cso", "scripts/usage.py"))
    b.write_variant("getSkillFile", "lark-im", b.skill_file("lark-im", "SKILL.md"))

    # Plugins / market
    plugins = demo["plugins_installed"]
    b.write("listPlugins", {"items": [b.map_plugin(p) for p in plugins]})
    for plugin in plugins:
        b.write_variant("getPlugin", plugin["id"], b.map_plugin(plugin, detail=True))
    b.write("getPlugin", b.map_plugin(plugins[6], detail=True))  # cc
    b.write(
        "getPluginSettings",
        {
            "values": {"morning_brief": True, "focus": ["noeta", "relaydesk"]},
            "secrets_configured": [],
            "fields": [{"key": "morning_brief", "type": "boolean", "label": "早报"}],
        },
    )
    b.write("listMarketSources", {"items": [b.map_source(s) for s in demo["plugin_markets"]]})
    b.write("listMarketEntries", {"items": [b.map_market_entry(e) for e in demo["plugins_market"]]})
    for entry in demo["plugins_market"]:
        b.write_variant("getMarketEntry", entry["id"], b.map_market_entry(entry))
    b.write("getMarketEntry", b.map_market_entry(demo["plugins_market"][0]))
    b.write("listCards", {"items": b.map_cards()})

    # Settings / usage
    b.write("getGeneralSettings", b.general_settings())
    b.write(
        "getAppearanceSettings", {"theme": "auto", "mode": "simple", "storage_key": "sm3-theme"}
    )
    b.write(
        "pickSessionTarget",
        {
            "kind": "worker",
            "id": "cc",
            "project_id": "relaydesk",
            "reason": "这是改代码的事",
            "picked": True,
        },
    )
    b.write("getAbout", b.about())
    b.write("getUsage", b.map_usage())

    # Live frame examples (validated against Live* schemas, not operations).
    frame_examples = [
        (
            "live/LiveClientSubscribe.json",
            "LiveClientMessage",
            {"op": "subscribe", "topics": ["tree", "overview", "asks", "session:w502"]},
        ),
        (
            "live/LiveClientUnsubscribe.json",
            "LiveClientMessage",
            {"op": "unsubscribe", "topics": ["session:w502"]},
        ),
        ("live/LiveClientPing.json", "LiveClientMessage", {"op": "ping"}),
        (
            "live/LiveClientTerminalInput.json",
            "LiveClientMessage",
            {"op": "input", "topic": "terminal:w502", "data": "make check\n"},
        ),
        (
            "live/LiveClientTerminalResize.json",
            "LiveClientMessage",
            {"op": "resize", "topic": "terminal:w502", "cols": 120, "rows": 30},
        ),
        (
            "live/LiveServerDataSnapshot.json",
            "LiveServerMessage",
            {"topic": "asks", "op": "snapshot", "data": [b.map_ask(demo["asks"][0])]},
        ),
        (
            "live/LiveServerDataAppend.json",
            "LiveServerMessage",
            {"topic": "session:w502", "op": "append", "data": b.entries_for("w502")[-1]},
        ),
        (
            "live/LiveServerDataTree.json",
            "LiveServerMessage",
            {"topic": "tree", "op": "snapshot", "data": b.map_tree()},
        ),
        (
            "live/LiveServerDataOverview.json",
            "LiveServerMessage",
            {"topic": "overview", "op": "snapshot", "data": b.map_overview()},
        ),
        (
            "live/LiveServerDataAsks.json",
            "LiveServerMessage",
            {
                "topic": "asks",
                "op": "snapshot",
                "data": [b.map_ask(a) for a in demo["asks"] if a["status"] == "open"],
            },
        ),
        (
            "live/LiveServerDataSessionEntry.json",
            "LiveServerMessage",
            {
                "topic": "session:w502",
                "op": "upsert",
                "data": {"entry": b.entries_for("w502")[-1]},
            },
        ),
        (
            "live/LiveServerDataSession.json",
            "LiveServerMessage",
            {
                "topic": "session:w502",
                "op": "upsert",
                "data": {"session": b.map_session(b.sessions["w502"])},
            },
        ),
        (
            "live/LiveServerDataSessionSnapshot.json",
            "LiveServerMessage",
            {
                "topic": "session:w502",
                "op": "snapshot",
                "data": {
                    "session": b.map_session(b.sessions["w502"]),
                    "items": b.entries_for("w502"),
                    "next_cursor": None,
                },
            },
        ),
        (
            "live/LiveServerDataPartial.json",
            "LiveServerMessage",
            {
                "topic": "session:w502",
                "op": "upsert",
                "data": {
                    "session_id": "w502",
                    "partial": {"type": "said", "text": "先看转发层", "partial": True},
                },
            },
        ),
        (
            "live/LiveServerDataThing.json",
            "LiveServerMessage",
            {"topic": "thing:t502", "op": "upsert", "data": b.map_trace(demo["traces"][0])},
        ),
        (
            "live/LiveServerDataPlugins.json",
            "LiveServerMessage",
            {
                "topic": "plugins",
                "op": "upsert",
                "data": {"items": [b.map_plugin(p) for p in demo["plugins_installed"][:3]]},
            },
        ),
        (
            "live/LiveServerDataMachines.json",
            "LiveServerMessage",
            {
                "topic": "machines",
                "op": "upsert",
                "data": [b.map_machine(m) for m in demo["machines"]],
            },
        ),
        (
            "live/LiveServerDataProjects.json",
            "LiveServerMessage",
            {
                "topic": "projects",
                "op": "upsert",
                "data": [b.map_project(p) for p in demo["projects"]],
            },
        ),
        ("live/LiveServerPong.json", "LiveServerMessage", {"op": "pong"}),
        (
            "live/LiveServerTerminalOpen.json",
            "LiveServerMessage",
            {"op": "open", "topic": "terminal:w502", "cols": 120, "rows": 30},
        ),
        (
            "live/LiveServerTerminalOutput.json",
            "LiveServerMessage",
            {"op": "output", "topic": "terminal:w502", "data": "42 passed in 6.1s\r\n"},
        ),
        (
            "live/LiveServerTerminalExit.json",
            "LiveServerMessage",
            {"op": "exit", "topic": "terminal:w502", "code": 0},
        ),
        (
            "live/LiveServerTerminalNotOpened.json",
            "LiveServerMessage",
            {
                "op": "exit",
                "topic": "terminal:main",
                "code": -1,
                "reason": "session main does not work on a branch",
            },
        ),
    ]
    for rel, schema, body in frame_examples:
        (EXAMPLES_DIR / rel).write_text(
            json.dumps(scrub(body), ensure_ascii=False, indent=2) + "\n"
        )
        b.manifest.append({"file": rel, "schema": schema})

    (EXAMPLES_DIR / "manifest.json").write_text(
        json.dumps({"examples": b.manifest}, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"wrote {len(b.manifest)} example files to {EXAMPLES_DIR}")


# The remaining mapper helpers are attached as methods via a mixin-like extension.
def _agent_things(self: Builder, agent_id: str) -> dict[str, Any]:
    asks, running, done, schedules = [], [], [], []
    for ask in self.d["asks"]:
        session = self.sessions.get(ask["session_id"], {})
        if session.get("agent_id") == agent_id or agent_id in [
            self.sessions.get(s, {}).get("agent_id") for s in ask.get("also_shown_in", [])
        ]:
            asks.append(self.map_ask(ask))
    for session in self.sessions.values():
        parent = self.sessions.get(session.get("parent_session_id", ""))
        is_child_worker = session.get("worker") and parent and parent.get("agent_id") == agent_id
        if session.get("agent_id") == agent_id or is_child_worker:
            if session.get("state") == "run":
                running.append(self.map_session(session))
    for row in self.d["done_log"]:
        if row["agent_or_worker"] == agent_id:
            done.append(self.map_done(row))
    for schedule in self.d["schedules"]:
        if schedule["agent_id"] == agent_id:
            schedules.append(self.map_schedule(schedule))
    return scrub({"asks": asks, "running": running, "done": done, "schedules": schedules})


def _file_history(self: Builder, agent_id: str) -> dict[str, Any]:
    return {
        "items": [
            {
                "id": "a1b2c3d4e5f6",
                "short_id": "a1b2c3d",
                "at": "2026-12-16T11:04:00+08:00",
                "author": self.agent_actor("review"),
                "message": "review: 补充客户报错先查上游状态",
                "files": [f"agents/{agent_id}/SOUL.md"],
            },
            {
                "id": "0f9e8d7c6b5a",
                "short_id": "0f9e8d7",
                "at": "2026-12-15T09:20:00+08:00",
                "author": self.agent_actor(agent_id),
                "message": "Update agents/cs/SOUL.md",
                "summary": "改了 SOUL.md",
                "files": [f"agents/{agent_id}/SOUL.md"],
            },
        ]
    }


def _file_commit(self: Builder, agent_id: str) -> dict[str, Any]:
    newest = _file_history(self, agent_id)["items"][0]
    diff = (
        f"diff --git a/agents/{agent_id}/SOUL.md b/agents/{agent_id}/SOUL.md\n"
        f"--- a/agents/{agent_id}/SOUL.md\n+++ b/agents/{agent_id}/SOUL.md\n"
        "@@ -6,3 +6,4 @@\n"
        " - 先回一句「收到，在查」，再去查。\n"
        "+- 客户报错，先查上游状态和最近 1 小时的错误日志，再回客户。\n"
        " - 说短话，给结论和预计时间，不讲内部细节。\n"
    )
    return {**newest, "diff": diff}


def _models_config(self: Builder) -> dict[str, Any]:
    m = self.d["models"]
    return scrub(
        {
            "default_model": m["default_model"],
            "agent_model_choices": m["agent_model_choices"],
            "providers": [self.map_provider(p) for p in m["providers"]],
        }
    )


def _map_provider(self: Builder, p: dict[str, Any]) -> dict[str, Any]:
    return scrub(
        {
            "id": p["id"],
            "name": p["name"],
            "endpoint": None,
            "key_masked": "sk-…41f" if p["id"] == "ds" else None,
            "enabled": p.get("enabled", True),
            "status": "ok",
            "status_text": next(
                (r.get("status", {}).get("text") for r in p.get("rows", []) if r.get("status")),
                "连着",
            ),
            "models": [],
            "model_count": 12 if p["id"] == "relay" else 1,
        }
    )


def _map_channel(self: Builder, c: dict[str, Any]) -> dict[str, Any]:
    return scrub(
        {
            "id": c["id"],
            "label": c["label"],
            "name": c["name"],
            "account": c.get("account") or None,
            "plugin_id": c.get("plugin_id"),
            "fallback_agent_applies": c.get("fallback_agent_applies", False),
            "enabled": True,
        }
    )


def _map_person(self: Builder, p: dict[str, Any]) -> dict[str, Any]:
    return scrub(
        {
            "id": p["id"],
            "display_name": p["display_name"],
            "channels": p.get("channels", []),
            "allowlisted": any(b.get("match_type") == "allowlist_dms" for b in self.d["bindings"]),
        }
    )


def _map_schedule(self: Builder, s: dict[str, Any]) -> dict[str, Any]:
    return scrub(
        {
            "id": s["id"],
            "title": s["title"],
            "when": s["when"],
            "cron": None,
            "timezone": "Asia/Shanghai",
            "agent_id": s["agent_id"],
            "agent": self.agent_actor(s["agent_id"]),
            **schedule_action(s),
            "enabled": True,
            "session_ids": s.get("session_ids", []),
            "last_run_at": "2026-12-16T09:00:00+08:00" if s["id"] != "sch-duty-tickets" else None,
            "next_run_at": None,
        }
    )


def _map_skill(self: Builder, skill: dict[str, Any]) -> dict[str, Any]:
    raw_scope = skill.get("scope", "all")
    if isinstance(raw_scope, dict):
        scope_code = "agent" if "agent" in raw_scope else "plugin"
        owner_agent = raw_scope.get("agent")
        plugin_id = raw_scope.get("plugin")
    else:
        scope_code = raw_scope
        owner_agent = skill["id"] if raw_scope == "agent" else None
        plugin_id = None
    return scrub(
        {
            "id": skill["id"],
            "name": skill["name"],
            "description": skill.get("description"),
            "dir": skill["dir"],
            "scope": scope_code,
            "owner_agent_id": owner_agent or ("cs" if skill["id"] == "cso" else None),
            "plugin_id": plugin_id
            or (
                "feishu"
                if skill["id"].startswith("lark")
                else ("telegram" if skill["id"] == "tgs" else None)
            ),
            "scope_label": skill["scope_label"],
            "read_only": skill["read_only"],
            "files": [{"path": f["path"], "language": None} for f in skill["files"]],
        }
    )


def _skills_list(self: Builder) -> dict[str, Any]:
    return scrub(
        {
            "items": [self.map_skill(s) for s in self.d["skills"]],
            "tree": [
                {
                    "name": "skills",
                    "path": "skills",
                    "type": "dir",
                    "children": [
                        {"name": s["name"], "path": s["path"], "type": "dir"}
                        for s in self.d["skills"]
                    ],
                },
                {"name": "agents", "path": "agents", "type": "dir"},
                {"name": "plugins", "path": "plugins", "type": "dir"},
            ],
        }
    )


def _skill_file(self: Builder, skill_id: str, path: str) -> dict[str, Any]:
    skill = next(s for s in self.d["skills"] if s["id"] == skill_id)
    file = next(f for f in skill["files"] if f["path"] == path)
    frontmatter = (
        {"name": skill["name"], "description": skill.get("description", "")}
        if path == "SKILL.md"
        else {}
    )
    return scrub(
        {
            "path": path,
            "content": file["content"],
            "frontmatter": frontmatter,
            "editable": not skill["read_only"],
            "language": "python"
            if path.endswith(".py")
            else ("html" if path.endswith(".html") else None),
        }
    )


def _map_source(self: Builder, repo: str) -> dict[str, Any]:
    return scrub(
        {
            "id": re.sub(r"[^a-z0-9]+", "-", repo.lower()),
            "repo": repo,
            "url": f"https://github.com/{repo}",
            "entries_count": 8,
            "default_branch": "main",
        }
    )


def _general_settings(self: Builder) -> dict[str, Any]:
    g = self.d["general_settings"]
    return scrub(
        {
            "fallback_agent": g["fallback_agent"],
            "default_coder": g["default_coder"],
            "notify_channel": g["notify_channel"],
            "notify_choices": g["notify_choices"],
            "notify_unreachable": [c for c in g["notify_choices"] if c == "fs"],
            "default_model": g["default_model"],
            "backup_dir": g["backup_dir"],
            "quick_tiers": [
                {
                    "tier": m["tier"],
                    "worker": g["default_coder"],
                    "model": m["id"],
                    "effort": m["default_effort"],
                    "custom": False,
                }
                for tier in ("fast", "balanced", "deep")
                for m in self.workers[g["default_coder"]]["models"]
                if m["tier"] == tier
            ],
        }
    )


def _about(self: Builder) -> dict[str, Any]:
    a = self.d["about"]
    return scrub(dict(a))


def _preview_for(self: Builder, session_id: str) -> dict[str, Any]:
    preview = self.d["repo_content"]["browser_preview"]
    if session_id == "w502":
        return scrub({"url": preview["url"], "title": "relaydesk 额度页", "status": "running"})
    return {"url": None, "title": None, "status": "unknown"}


def _pr_for(self: Builder, session_id: str) -> dict[str, Any]:
    pr = next((p for p in self.d["pull_requests"] if p["session_id"] == session_id), None)
    if not pr:
        return None
    session = self.sessions[session_id]
    merge_state = {"wait": "waiting", "run": "merging", "done": "merged"}.get(
        session.get("state"), "open"
    )
    return scrub(
        {
            "id": pr["id"],
            "project_id": pr["project_id"],
            "number": pr["number"],
            "title": pr["title"],
            "head": pr["head"],
            "base": pr["base"],
            "url": "https://prakta.example/relaydesk/pull/41",
            "session_id": session_id,
            "merge_state": merge_state,
            "merge_state_text": session.get("state_text", "等你合"),
            "checks": [
                {
                    **c,
                    "state": {"done": "passed", "running": "running", "pending": "pending"}.get(
                        c["state"], c["state"]
                    ),
                }
                for c in pr["checks"]
            ],
            "review": {"state": "passed", "text": "没有要改的"},
            "ask_id": "a502",
            "ask": self.map_ask(self.asks["a502"]),
        }
    )


def _thing_trace_for(self: Builder, thing_id: str) -> dict[str, Any]:
    ask_ids = {a["id"] for a in self.d["asks"] if a.get("thing_id") == thing_id}
    trace = next(
        (
            t
            for t in self.d["traces"]
            if t["id"] == thing_id
            or t.get("ask_id") == thing_id
            or t["id"] in ask_ids
            or t.get("ask_id") in ask_ids
        ),
        None,
    )
    if trace:
        return self.map_trace(trace)
    return {"thing_id": thing_id, "lanes": [], "steps": []}


# Attach helpers (kept out of the constructor body for readability).
Builder.agent_things = _agent_things
Builder.file_history = _file_history
Builder.file_commit = _file_commit
Builder.models_config = _models_config
Builder.map_provider = _map_provider
Builder.map_channel = _map_channel
Builder.map_person = _map_person
Builder.map_schedule = _map_schedule
Builder.map_skill = _map_skill
Builder.skills_list = _skills_list
Builder.skill_file = _skill_file
Builder.map_source = _map_source
Builder.general_settings = _general_settings
Builder.about = _about
Builder.preview_for = _preview_for
Builder.pr_for = _pr_for
Builder.thing_trace_for = _thing_trace_for


if __name__ == "__main__":
    build()
