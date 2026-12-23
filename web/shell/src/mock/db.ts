import type {
  ActorRef,
  Agent,
  Ask,
  Card,
  Diff,
  DoneEntry,
  Overview,
  PanelData,
  Project,
  Schedule,
  Session,
  SessionEntry,
  SessionTrace,
  ToolCall,
  TraceStep,
  Tree,
  TreeAgentSession,
  Worker,
} from "../api/types";
import { example, exampleKeys } from "./examples";

export type Emit = (topic: string, op: "snapshot" | "upsert" | "append" | "remove", data: unknown) => void;

const DEMO_NOW = Date.parse("2026-12-16T14:33:00+08:00");

/**
 * The mock world: examples loaded once into mutable state, with the derived
 * views (tree, overview, traces) kept consistent as the scripted stories run.
 * Live frames carry the server's shapes (schemas/api.yaml `LiveFrameData`):
 * a new entry is a bare `append`, a changed one `upsert {entry}`, a session
 * `upsert {session}` on its topic and on `sessions`, a reply streams as
 * `LivePartial` upserts.
 */
export class MockDb {
  sessions = new Map<string, Session>();
  entries = new Map<string, SessionEntry[]>();
  asks = new Map<string, Ask>();
  traces = new Map<string, SessionTrace>();
  /** Trace steps that follow an ask's answer, keyed by ask id. */
  traceAfter = new Map<string, TraceStep[]>();
  tree: Tree;
  overview: Overview;
  cards: { items: Card[] };
  /** Plugin panel data by `<session>-<panel>`. */
  panels = new Map<string, PanelData>();
  schedules = new Map<string, Schedule>();
  agents: Agent[];
  workers: Worker[];
  private started = Date.now();
  /** Sessions the stories changed; their tree time becomes the change time. */
  private touched = new Set<string>();
  private listeners = new Set<Emit>();

  constructor() {
    for (const s of example<{ items: Session[] }>("listSessions")?.items ?? []) {
      this.sessions.set(s.id, example<Session>("getSession", s.id) ?? s);
    }
    for (const id of this.sessions.keys()) {
      const page = example<{ items: SessionEntry[] }>("listSessionEntries", id);
      this.entries.set(id, page?.items ?? []);
    }
    for (const a of example<{ items: Ask[] }>("listAsks")?.items ?? []) this.asks.set(a.id, a);
    this.tree = example<Tree>("getTree")!;
    this.overview = example<Overview>("getOverview")!;
    this.cards = example<{ items: Card[] }>("listCards") ?? { items: [] };
    this.agents = example<{ items: Agent[] }>("listAgents")?.items ?? [];
    this.workers = example<{ items: Worker[] }>("listWorkers")?.items ?? [];
    for (const a of this.agents) {
      if (a.dm_session_id && !this.sessions.has(a.dm_session_id)) this.addDm(a);
    }
    this.loadTraces();
    for (const s of example<{ items: Schedule[] }>("listSchedules")?.items ?? []) this.schedules.set(s.id, s);
    for (const key of exampleKeys("getSessionPanel")) this.panels.set(key, example<PanelData>("getSessionPanel", key)!);
    this.derive();
  }

  /* ----------------------------- events ----------------------------- */

  on(listener: Emit) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  emit(topic: string, op: "snapshot" | "upsert" | "append" | "remove", data: unknown) {
    this.listeners.forEach((l) => l(topic, op, data));
  }

  /** A branch panel for any worker: fix-502's canned data, else built from the session's own examples. */
  panel(sessionId: string, panelId: string): PanelData | undefined {
    const canned = this.panels.get(`${sessionId}-${panelId}`);
    if (canned) return canned;
    const s = this.sessions.get(sessionId);
    if (!s || s.kind !== "worker" || !s.place.branch) return undefined;
    if (panelId === "changes") {
      const own = exampleKeys("getSessionDiff").includes(sessionId);
      const files = own ? (example<Diff>("getSessionDiff", sessionId)?.files ?? []) : [];
      return {
        id: "changes",
        title: "改动",
        icon: "diff",
        data: {
          type: "diff",
          base: "main",
          head: s.place.branch,
          files: files.map((f) => ({
            path: f.path,
            additions: f.added ?? 0,
            deletions: f.removed ?? 0,
            patch: f.hunks.map((h) => h.text).join("\n"),
          })),
        },
      };
    }
    if (panelId === "pr") return { id: "pr", title: "PR", icon: "gh", data: { type: "rows", title: "此分支暂无 PR", rows: [] } };
    return this.panels.get(`w502-${panelId}`);
  }

  snapshotFor(topic: string): unknown {
    if (topic === "tree") return this.tree;
    if (topic === "overview") return this.overview;
    if (topic === "asks") return [...this.asks.values()].filter((a) => a.state === "open");
    if (topic === "sessions") return { items: [...this.sessions.values()] };
    if (topic.startsWith("thing:")) {
      return [...this.traces.values()].find((t) => t.thing.id === topic.slice(6))?.trace ?? null;
    }
    if (topic.startsWith("session:")) {
      const id = topic.slice(8);
      const session = this.sessions.get(id);
      return session ? { session, items: this.entries.get(id) ?? [], next_cursor: null } : null;
    }
    return undefined;
  }

  /* ----------------------------- clock ------------------------------ */

  now(): string {
    const t = new Date(DEMO_NOW + (Date.now() - this.started));
    const shifted = new Date(t.getTime() + 8 * 3600_000);
    return `${shifted.toISOString().slice(0, 19)}+08:00`;
  }

  /* ----------------------------- reads ------------------------------ */

  trace(sessionId: string): SessionTrace | undefined {
    const direct = this.traces.get(sessionId);
    if (direct) return direct;
    const s = this.sessions.get(sessionId);
    if (!s) return undefined;
    const shared = [...this.traces.values()].find((t) => s.thing_id && t.thing.id === s.thing_id);
    const thing = shared?.thing ?? {
      id: s.thing_id ?? `t-${s.id}`,
      title: s.title,
      status: s.status === "running" ? "running" : s.status === "waiting" ? "waiting" : "done",
      root_session_id: s.root_session_id ?? s.id,
      created_at: s.created_at,
      session_ids: [s.id],
    };
    return {
      thing: thing as SessionTrace["thing"],
      trace: shared?.trace ?? { thing_id: thing.id, lanes: [], steps: [] },
      raw_entries: this.entries.get(sessionId) ?? [],
    };
  }

  /* ----------------------------- writes ----------------------------- */

  nextSeq(sessionId: string): number {
    const list = this.entries.get(sessionId) ?? [];
    return list.reduce((m, e) => Math.max(m, e.seq), 0) + 1;
  }

  append(sessionId: string, partial: Omit<SessionEntry, "id" | "seq" | "at"> & { at?: string }): SessionEntry {
    const seq = this.nextSeq(sessionId);
    const entry = { at: this.now(), ...partial, id: `${sessionId}#${seq}`, seq } as SessionEntry;
    this.entries.set(sessionId, [...(this.entries.get(sessionId) ?? []), entry]);
    this.emit(`session:${sessionId}`, "append", entry);
    return entry;
  }

  replaceEntry(sessionId: string, entry: SessionEntry) {
    const list = this.entries.get(sessionId) ?? [];
    this.entries.set(
      sessionId,
      list.map((e) => (e.id === entry.id ? entry : e)),
    );
    this.emit(`session:${sessionId}`, "upsert", { entry });
  }

  /** One streamed fragment of a reply (`LivePartial`). */
  partial(sessionId: string, type: "said" | "thought", text: string, reset = false) {
    this.emit(`session:${sessionId}`, "upsert", {
      session_id: sessionId,
      partial: { type, text, partial: true },
      ...(reset ? { reset } : {}),
    });
  }

  liveTool(sessionId: string): SessionEntry | undefined {
    return [...(this.entries.get(sessionId) ?? [])].reverse().find((e) => e.kind === "tool" && e.live);
  }

  /** Prototype step semantics: same command as the last step replaces it, else appends. */
  step(sessionId: string, step: ToolCall) {
    let tool = this.liveTool(sessionId);
    const s = this.sessions.get(sessionId);
    if (!tool) {
      tool = this.append(sessionId, {
        speaker: s?.actor ?? { kind: "system", id: "system", name: "system" },
        kind: "tool",
        tools: [],
        live: true,
        side_talk: false,
      });
    }
    const tools = [...(tool.tools ?? [])];
    const last = tools[tools.length - 1];
    if (last && last.name === step.name && last.arg === step.arg) tools[tools.length - 1] = step;
    else tools.push(step);
    this.replaceEntry(sessionId, { ...tool, tools, tool: tools[0] });
    this.updateSession(sessionId, { now: step.arg ? `${step.arg}`.replace(/ [+][\d,]+( [−-][\d,]+)?$/, "") : null });
  }

  finishTool(sessionId: string, duration = "1 分钟") {
    const tool = this.liveTool(sessionId);
    if (!tool) return;
    const tools = (tool.tools ?? []).map((t) => ({ ...t, status: "completed" as const }));
    this.replaceEntry(sessionId, { ...tool, tools, tool: tools[0], live: false, duration });
  }

  updateSession(id: string, patch: Partial<Session>) {
    const s = this.sessions.get(id);
    if (!s) return;
    const next = { ...s, unread: !s.own_terminal, ...patch, updated_at: this.now() };
    this.touched.add(id);
    this.sessions.set(id, next);
    this.publishSession(next);
  }

  /** The owner read (or marked unread) a session: no activity, so its time stays. */
  markRead(id: string, read: boolean): Session | undefined {
    const s = this.sessions.get(id);
    if (!s) return undefined;
    const next = { ...s, unread: !read && !s.own_terminal };
    this.sessions.set(id, next);
    this.publishSession(next);
    this.publishDerived();
    return next;
  }

  /** A setting of the session changed: no activity, so neither its time nor its unread mark move. */
  patchSession(id: string, patch: Partial<Session>): Session | undefined {
    const s = this.sessions.get(id);
    if (!s) return undefined;
    const next = { ...s, ...patch };
    this.sessions.set(id, next);
    this.publishSession(next);
    return next;
  }

  publishSession(session: Session) {
    this.emit(`session:${session.id}`, "upsert", { session });
    this.emit("sessions", "upsert", { session });
  }

  updateAsk(ask: Ask) {
    this.asks.set(ask.id, ask);
    this.emit("asks", "upsert", ask);
    for (const sid of [ask.session_id, ...(ask.also_shown_in ?? [])]) {
      const s = this.sessions.get(sid);
      if (s) this.updateSession(sid, { open_asks: s.open_asks.filter((x) => x !== ask.id) });
    }
  }

  prependDone(entry: Omit<DoneEntry, "id" | "at" | "day">) {
    const done = { ...entry, id: `done-${Date.now().toString(36)}`, at: this.now(), day: "today" } as DoneEntry;
    this.overview = { ...this.overview, done_today: [done, ...this.overview.done_today] };
  }

  setThingStatus(thingId: string, status: "waiting" | "running" | "done") {
    for (const [sid, t] of this.traces) {
      if (t.thing.id === thingId) this.traces.set(sid, { ...t, thing: { ...t.thing, status } });
    }
    this.publishThing(thingId);
  }

  /** The server publishes a thing's view (`Thing`) on `thing:<id>` when it changes. */
  private publishThing(thingId: string) {
    const t = [...this.traces.values()].find((x) => x.thing.id === thingId);
    if (t) this.emit(`thing:${thingId}`, "upsert", t.thing);
  }

  /** Swaps the pending trace step of an ask for the steps that follow the answer. */
  answerTrace(askId: string, answerLabel: string, followUps: boolean) {
    // Traces are keyed by the thing id (t502); asks name their thing (a502).
    const thingId = this.asks.get(askId)?.thing_id ?? askId;
    const after = this.traceAfter.get(thingId) ?? this.traceAfter.get(askId);
    let changed = "";
    for (const [sid, t] of this.traces) {
      const i = t.trace.steps.findIndex((s) => s.pending);
      if (i < 0 || t.trace.thing_id !== thingId) continue;
      const tail: TraceStep[] =
        followUps && after
          ? after.map((s, j) => (j === 0 && s.owner ? { ...s, text: answerLabel, at: this.now() } : s))
          : [{ lane: t.trace.steps[i]!.lane, kind: "message", text: answerLabel, owner: true, at: this.now() }];
      const steps = [...t.trace.steps.slice(0, i), ...tail];
      const next = { ...t, trace: { ...t.trace, steps } };
      this.traces.set(sid, next);
      changed = t.thing.id;
    }
    if (changed) this.publishThing(changed);
  }

  /** A Bot created from the form or the CLI: listed, in the tree, with its 主对话. */
  addAgent(a: Agent) {
    this.agents = [...this.agents, a];
    this.tree = {
      ...this.tree,
      agents: [
        ...this.tree.agents,
        { agent: a, sessions: [], worker_sessions: [], scheduled_sessions: [], open_asks: 0, busy: false, overflow_count: 0 },
      ],
    };
    this.addDm(a);
    this.publishDerived();
  }

  /** A Bot's SOUL header fields changed (PATCH /api/agents/:id). */
  updateAgent(id: string, changes: Partial<Agent>): Agent | undefined {
    const current = this.agents.find((a) => a.id === id);
    if (!current) return undefined;
    const next = { ...current, ...changes };
    this.agents = this.agents.map((a) => (a.id === id ? next : a));
    this.tree = { ...this.tree, agents: this.tree.agents.map((t) => (t.agent.id === id ? { ...t, agent: next } : t)) };
    this.publishDerived();
    return next;
  }

  /** A project the owner added: with no branches yet the server lists it with the quiet ones. */
  addProject(project: Project) {
    this.tree = { ...this.tree, quiet_projects: [...(this.tree.quiet_projects ?? []), project] };
    this.publishDerived();
  }

  /** A merged branch leaves the tree with its worktree. */
  removeBranch(projectId: string, branch: string) {
    this.tree = {
      ...this.tree,
      projects: this.tree.projects.map((p) =>
        p.project.id === projectId ? { ...p, branches: p.branches.filter((b) => b.name !== branch) } : p,
      ),
    };
    this.publishDerived();
  }

  /** The owner renamed a workspace; "" clears its title. */
  renameBranch(projectId: string, branch: string, title: string) {
    this.tree = {
      ...this.tree,
      projects: this.tree.projects.map((p) =>
        p.project.id === projectId
          ? { ...p, branches: p.branches.map((b) => (b.name === branch ? { ...b, title: title || null } : b)) }
          : p,
      ),
    };
    this.publishDerived();
  }

  /** Recomputes the tree and overview from sessions and asks, then publishes both. */
  publishDerived() {
    this.derive();
    this.emit("tree", "upsert", this.tree);
    this.emit("overview", "upsert", this.overview);
  }

  /** Counts and lists the server derives (tree badges, overview figures and rows). */
  private derive() {
    const open = [...this.asks.values()].filter((a) => a.state === "open");
    const row = (r: TreeAgentSession): TreeAgentSession => {
      const s = this.sessions.get(r.id);
      if (!s) return r;
      return {
        ...r,
        status: s.status,
        state_text: s.state_text ?? null,
        now: s.now ?? null,
        open_asks: s.open_asks.length,
        time_label: this.touched.has(r.id) ? s.updated_at.slice(11, 16) : r.time_label,
        unread: s.unread ?? r.unread,
      };
    };
    this.tree = {
      ...this.tree,
      open_ask_count: open.length,
      agents: this.tree.agents.map((a) => {
        const sessions = a.sessions.map(row);
        const worker_sessions = (a.worker_sessions ?? []).map(row);
        const all = [...sessions, ...worker_sessions];
        const asks = open.filter((x) => this.sessions.get(x.session_id)?.actor.id === a.agent.id).length;
        return {
          ...a,
          sessions,
          worker_sessions,
          open_asks: asks,
          busy: all.some((s) => s.status === "running"),
          dm: a.dm ? row(a.dm) : a.dm,
          dm_unread: (a.agent.dm_session_id ? this.sessions.get(a.agent.dm_session_id)?.unread : undefined) ?? a.dm_unread,
        };
      }),
      projects: this.tree.projects.map((p) => ({
        ...p,
        open_asks: open.filter((x) =>
          p.branches.some((b) => b.session && (x.session_id === b.session.id || x.also_shown_in?.includes(b.session.id))),
        ).length,
        branches: p.branches.map((b) => ({
          ...b,
          session: b.session ? row(b.session) : b.session,
          ...(b.sessions ? { sessions: b.sessions.map(row) } : {}),
        })),
      })),
    };
    const running = [...this.sessions.values()].filter((s) => s.status === "running");
    const keep = this.overview.running.filter((r) => running.some((s) => s.id === r.session.id));
    const added = running
      .filter((s) => !keep.some((r) => r.session.id === s.id))
      .map((s) => ({
        session: s,
        title: this.traceTitle(s) ?? s.title,
        thing_id: s.thing_id ?? null,
        chain: [s.started_by, s.actor].filter(Boolean) as ActorRef[],
      }));
    const runningRows = [...keep.map((r) => ({ ...r, session: this.sessions.get(r.session.id) ?? r.session })), ...added];
    const figures = this.overview.figures.map((f) => {
      if (f.key === "wait") return { ...f, value: open.length };
      if (f.key === "run") return { ...f, value: runningRows.length };
      if (f.key === "done") return { ...f, value: this.overview.done_today.length };
      return f;
    });
    this.overview = { ...this.overview, open_asks: open, running: runningRows, figures };
  }

  private traceTitle(s: Session): string | undefined {
    if (!s.thing_id) return undefined;
    return [...this.traces.values()].find((t) => t.thing.id === s.thing_id)?.thing.title;
  }

  /* ----------------------------- setup ------------------------------ */

  private addDm(a: Agent) {
    const actor: ActorRef = { kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon };
    const at = "2026-12-16T09:00:00+08:00";
    this.sessions.set(a.dm_session_id!, {
      id: a.dm_session_id!,
      kind: "conversation",
      title: a.name,
      actor,
      place: { kind: "web" },
      status: "idle",
      started_by: { kind: "owner", id: "owner", name: "你" },
      thing_id: null,
      created_at: at,
      updated_at: at,
      open_asks: [],
      agent_id: a.id,
    } as Session);
    this.entries.set(a.dm_session_id!, []);
  }

  private loadTraces() {
    const keys = new Set(exampleKeys("getSessionTrace"));
    const fallback = example<SessionTrace>("getSessionTrace");
    if (fallback) {
      const root = fallback.thing.root_session_id ?? fallback.thing.session_ids?.[0];
      if (root && !keys.has(root)) this.traces.set(root, fallback);
    }
    for (const k of keys) {
      const t = example<SessionTrace>("getSessionTrace", k);
      if (t) this.traces.set(k, t);
    }
    // Examples list the steps that follow an answer right after the pending
    // one; the mock holds them back until the ask is answered.
    for (const [sid, t] of this.traces) {
      const i = t.trace.steps.findIndex((s) => s.pending);
      if (i >= 0) {
        this.traceAfter.set(t.trace.thing_id, t.trace.steps.slice(i + 1));
        this.traces.set(sid, { ...t, trace: { ...t.trace, steps: t.trace.steps.slice(0, i + 1) } });
      }
    }
  }
}
