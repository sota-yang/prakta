import type { QueryClient } from "@tanstack/react-query";
import type {
  Ask,
  LiveDataFrame,
  Overview,
  Session,
  SessionEntry,
  SessionTrace,
  Task,
  Tree,
} from "./types";

/** Query keys shared by the hooks and the live reducer. */
/** What is listened to on every page; an open conversation adds its own. */
export const LIVE_TOPICS = [
  "tree",
  "overview",
  "asks",
  "tasks",
  "sessions",
  "outputs",
  "memories",
  "plugins",
  "setup",
  "schedules",
  "bindings",
  "machines",
  "projects",
  "chats",
];

export const qk = {
  auth: ["auth"] as const,
  tree: ["tree"] as const,
  overview: ["overview"] as const,
  asks: ["asks"] as const,
  sessions: ["sessions"] as const,
  ask: (id: string) => ["ask", id] as const,
  session: (id: string) => ["session", id] as const,
  foundPlugins: ["foundPlugins"] as const,
  entries: (id: string) => ["entries", id] as const,
  /** Cursor of the page before the oldest cached entry; null when the cache starts at the first. */
  olderCursor: (id: string) => ["olderCursor", id] as const,
  tail: (id: string) => ["tail", id] as const,
  trace: (sessionId: string) => ["trace", sessionId] as const,
  thing: (id: string) => ["thing", id] as const,
  preview: (sessionId: string) => ["preview", sessionId] as const,
  workers: ["workers"] as const,
  models: ["models"] as const,
  agents: ["agents"] as const,
  agent: (id: string) => ["agent", id] as const,
  machines: ["machines"] as const,
  projects: ["projects"] as const,
  generalSettings: ["generalSettings"] as const,
  appearanceSettings: ["appearanceSettings"] as const,
  about: ["about"] as const,
  usage: ["usage"] as const,
  skills: ["skills"] as const,
  skillFile: (id: string, path: string) => ["skillFile", id, path] as const,
  plugin: (id: string) => ["plugin", id] as const,
  pluginSettings: (id: string) => ["pluginSettings", id] as const,
  pluginAccounts: (id: string) => ["pluginAccounts", id] as const,
  marketSources: ["marketSources"] as const,
  marketEntries: ["marketEntries"] as const,
  schedules: ["schedules"] as const,
  bindings: ["bindings"] as const,
  /** What the owner follows: under way, pinned, or finished lately. */
  following: ["tasks", "following"] as const,
  task: (id: string) => ["task", id] as const,
  outputs: (sessionId: string) => ["outputs", sessionId] as const,
  output: (id: string) => ["output", id] as const,
  memories: (agentId: string) => ["memories", agentId] as const,
  memory: (agentId: string, file: string) => ["memory", agentId, file] as const,
  sessionMemories: (sessionId: string) => ["sessionMemories", sessionId] as const,
  chats: (agentId: string) => ["chats", agentId] as const,
  views: ["views"] as const,
  sessionViews: (sessionId: string) => ["views", sessionId] as const,
  actionRuns: (sessionId: string) => ["actionRuns", sessionId] as const,
  actions: ["actions"] as const,
  events: ["events"] as const,
  agentPlugins: (agentId: string) => ["agentPlugins", agentId] as const,
  ownerProfile: ["ownerProfile"] as const,
  setup: (kind: string, id: string) => ["setup", kind, id] as const,
};

type Items<T> = { items: T[] };

const FOLLOWED_MS = 7 * 86_400_000;

/** The rule of `GET /api/tasks?following=true`. */
export function isFollowed(t: Task): boolean {
  return !t.archived && (t.pinned || t.state !== "done" || Date.now() - Date.parse(t.done_at ?? t.updated_at) < FOLLOWED_MS);
}

/** Writes a task to its own key and to what the owner follows; other lists are refetched. */
export function putTask(qc: QueryClient, task: Task) {
  // A list row carries the first line of the result, an opened task all of it.
  qc.setQueryData<Task>(qk.task(task.id), (d) =>
    d?.result && task.result && d.done_at === task.done_at && d.result.length > task.result.length ? { ...task, result: d.result } : task,
  );
  qc.setQueryData<Items<Task>>(qk.following, (d) => {
    if (!d) return d;
    const rest = d.items.filter((t) => t.id !== task.id);
    return { items: isFollowed(task) ? [task, ...rest] : rest };
  });
  void qc.invalidateQueries({ queryKey: ["tasks", "list"] });
}

/**
 * The reply streaming into a session (`LivePartial` frames), shown after its
 * timeline until the recorded entry lands. `stale` drops fragments until a
 * `reset` starts the next stream: set when a snapshot arrives mid-stream,
 * since the text before it is lost.
 */
export interface LiveTail {
  said: string;
  thought: string;
  stale?: boolean;
}

const NO_TAIL: LiveTail = { said: "", thought: "" };

interface Partial {
  partial: { type: "said" | "thought"; text: string };
  reset?: boolean;
}

function isPartial(x: unknown): x is Partial {
  if (!x || typeof x !== "object" || !("partial" in x)) return false;
  const p = (x as { partial: unknown }).partial;
  return !!p && typeof p === "object" && "type" in p && "text" in p;
}

function applyPartial(qc: QueryClient, sessionId: string, p: Partial) {
  qc.setQueryData<LiveTail>(qk.tail(sessionId), (t) => {
    const cur = p.reset ? NO_TAIL : (t ?? NO_TAIL);
    if (cur.stale) return t;
    return p.partial.type === "thought"
      ? { ...cur, thought: cur.thought + p.partial.text }
      : { ...cur, said: cur.said + p.partial.text };
  });
}

function endTail(qc: QueryClient, sessionId: string) {
  qc.setQueryData<LiveTail>(qk.tail(sessionId), (t) => (t && (t.said || t.thought || t.stale) ? NO_TAIL : t));
}

/** Entries that close a streamed reply: what the agent or worker did next. */
function endsStream(e: SessionEntry): boolean {
  return e.speaker.kind !== "owner" && e.speaker.kind !== "person";
}

function isEntry(x: unknown): x is SessionEntry {
  return !!x && typeof x === "object" && "seq" in x && "speaker" in x && "kind" in x;
}

function isSession(x: unknown): x is Session {
  return !!x && typeof x === "object" && "actor" in x && "place" in x && "status" in x;
}

function idOf(data: unknown): string | undefined {
  if (typeof data === "string") return data;
  if (data && typeof data === "object" && "id" in data) {
    const id = (data as { id: unknown }).id;
    return typeof id === "string" ? id : undefined;
  }
  return undefined;
}

/** Provisional ids returned by the send route before the real entry lands:
 *  `<session>#sent-<n>`. Dense timeline ids look like `<session>#<seq>`. */
const PROVISIONAL_ID = /#sent-\d+$/;

function isProvisionalEntry(e: SessionEntry): boolean {
  return PROVISIONAL_ID.test(e.id);
}

const saysTheSame = (a: SessionEntry, b: SessionEntry) =>
  a.text === b.text && JSON.stringify(a.pictures?.map((p) => p.url)) === JSON.stringify(b.pictures?.map((p) => p.url));

/**
 * Reconcile the optimistic send bubble with the real timeline entry.
 *
 * `POST .../messages` returns a provisional `<session>#sent-N` entry because
 * noeta only queues the message in its inbox; the `InputTaken` event that
 * produces the dense `<session>#K` entry is appended asynchronously and the
 * live bridge delivers it about a second later. Same text and seq, different
 * id, so id-only dedupe renders two identical owner bubbles. Whichever order
 * the provisional and the real entry arrive in, they collapse to one:
 *   - a real entry consumes a matching provisional already in the list;
 *   - a late provisional is dropped when its real entry already landed.
 * One match consumes at most one entry, so two identical back-to-back
 * messages pair FIFO.
 */
function matchingProvisional(list: SessionEntry[], real: SessionEntry): number {
  if (isProvisionalEntry(real) || real.kind !== "message" || real.speaker?.kind !== "owner") {
    return -1;
  }
  let best = -1;
  let bestDistance = Number.POSITIVE_INFINITY;
  list.forEach((p, i) => {
    if (
      !isProvisionalEntry(p) ||
      p.kind !== "message" ||
      p.speaker?.kind !== "owner" ||
      !saysTheSame(p, real)
    ) {
      return;
    }
    // Exact seq wins; otherwise the closest predicted slot within a small
    // tolerance. Ties keep the earliest provisional (send order), so repeated
    // identical texts pair FIFO. The tolerance also keeps a stale provisional
    // from being consumed by an unrelated same-text message much later.
    const distance = Math.abs(p.seq - real.seq);
    if (distance <= 2 && distance < bestDistance) {
      bestDistance = distance;
      best = i;
    }
  });
  return best;
}

/** True when a provisional is already backed by a real entry at the same
 *  dense seq (the real entry won the race). Exact match only: a fuzzy match
 *  against an older same-text message could hide a genuinely new bubble. */
function hasMatchingReal(list: SessionEntry[], provisional: SessionEntry): boolean {
  if (provisional.kind !== "message" || provisional.speaker?.kind !== "owner") return false;
  return list.some(
    (r) =>
      !isProvisionalEntry(r) &&
      r.kind === "message" &&
      r.speaker?.kind === "owner" &&
      saysTheSame(r, provisional) &&
      r.seq === provisional.seq,
  );
}

/** Inserts or replaces an entry by id, keeping seq order. */
export function upsertEntry(list: SessionEntry[] | undefined, e: SessionEntry): SessionEntry[] {
  const cur = list ?? [];
  const i = cur.findIndex((x) => x.id === e.id);
  if (i >= 0) {
    const next = cur.slice();
    next[i] = e;
    return next;
  }
  if (isProvisionalEntry(e)) {
    // The real entry won the race and already reached the cache: never add
    // the stale optimistic bubble on top of it.
    if (hasMatchingReal(cur, e)) return cur;
    return [...cur, e].sort((a, b) => a.seq - b.seq);
  }
  const p = matchingProvisional(cur, e);
  const next = cur.slice();
  if (p >= 0) next[p] = e;
  else next.push(e);
  next.sort((a, b) => a.seq - b.seq);
  return next;
}

function replaceAsk(list: Ask[], ask: Ask, keepAnswered: boolean): Ask[] {
  const i = list.findIndex((a) => a.id === ask.id);
  const drop = ask.state !== "open" && !keepAnswered;
  if (i < 0) return drop ? list : [...list, ask];
  if (drop) return list.filter((a) => a.id !== ask.id);
  const next = list.slice();
  next[i] = ask;
  return next;
}

/**
 * One ask lives in several resources (asks list, overview, the ask itself).
 * Writing it here is what makes an answer given anywhere show everywhere.
 */
export function patchAskEverywhere(qc: QueryClient, ask: Ask) {
  qc.setQueryData<Ask>(qk.ask(ask.id), ask);
  qc.setQueryData<Items<Ask>>(qk.asks, (d) => (d ? { ...d, items: replaceAsk(d.items, ask, false) } : d));
  qc.setQueryData<Overview>(qk.overview, (d) => {
    if (!d) return d;
    const open = replaceAsk(d.open_asks, ask, false);
    if (open === d.open_asks) return d;
    return { ...d, open_asks: open };
  });
}

function removeAskEverywhere(qc: QueryClient, id: string) {
  qc.setQueryData<Items<Ask>>(qk.asks, (d) => (d ? { ...d, items: d.items.filter((a) => a.id !== id) } : d));
  qc.setQueryData<Overview>(qk.overview, (d) => (d ? { ...d, open_asks: d.open_asks.filter((a) => a.id !== id) } : d));
}

/** Writes a session to its own key and to the sessions index. */
export function putSession(qc: QueryClient, s: Session) {
  qc.setQueryData<Session>(qk.session(s.id), s);
  qc.setQueryData<Items<Session>>(qk.sessions, (d) => {
    if (!d) return d;
    const i = d.items.findIndex((x) => x.id === s.id);
    const items = d.items.slice();
    if (i >= 0) items[i] = s;
    else items.push(s);
    return { ...d, items };
  });
}

/** A session read or unread everywhere it shows, ahead of the server's tree upsert. */
export function patchUnread(qc: QueryClient, id: string, unread: boolean) {
  const row = <T extends { id: string; unread?: boolean }>(s: T): T => (s.id === id ? { ...s, unread } : s);
  qc.setQueryData<Session>(qk.session(id), (d) => (d ? { ...d, unread } : d));
  qc.setQueryData<Items<Session>>(qk.sessions, (d) => (d ? { ...d, items: d.items.map(row) } : d));
  qc.setQueryData<Tree>(qk.tree, (d) =>
    d
      ? {
          ...d,
          agents: d.agents.map((a) => ({
            ...a,
            sessions: a.sessions.map(row),
            ...(a.worker_sessions ? { worker_sessions: a.worker_sessions.map(row) } : {}),
            dm_unread: a.agent.dm_session_id === id ? unread : a.dm_unread,
          })),
          projects: d.projects.map((p) => ({
            ...p,
            branches: p.branches.map((b) => ({
              ...b,
              session: b.session ? row(b.session) : b.session,
              ...(b.sessions ? { sessions: b.sessions.map(row) } : {}),
            })),
          })),
        }
      : d,
  );
}

function invalidate(qc: QueryClient, keys: ReadonlyArray<readonly unknown[]>) {
  for (const key of keys) void qc.invalidateQueries({ queryKey: key });
}

const cachedSession = (qc: QueryClient, id: string) =>
  qc.getQueryData<Session>(qk.session(id)) ?? qc.getQueryData<Items<Session>>(qk.sessions)?.items.find((s) => s.id === id);

/** A session's work moved on: what its branch, its output and the views beside it show is out of date. */
function workMoved(qc: QueryClient, s: Session) {
  if (s.kind !== "worker") return;
  const branch = [s.project_id, s.branch];
  invalidate(qc, [qk.preview(s.id), ["branchDiff", ...branch], ["branchStatus", ...branch], ["branchFiles", ...branch], ["branchFile", ...branch], ["outputs"], ["viewData"]]);
}

/** Its status or line counts changed. Call before writing `s`. */
function noteSessionChange(qc: QueryClient, s: Session) {
  const before = cachedSession(qc, s.id);
  if (!before) return;
  if (before.status !== s.status || JSON.stringify(before.changes ?? null) !== JSON.stringify(s.changes ?? null)) workMoved(qc, s);
}

const completedSteps = (e: SessionEntry | undefined) => (e?.tools ?? []).filter((t) => t.status === "completed").length;

function applyEntry(qc: QueryClient, sessionId: string, e: SessionEntry, appended = false) {
  const before = qc.getQueryData<SessionEntry[]>(qk.entries(sessionId))?.find((x) => x.id === e.id);
  qc.setQueryData<SessionEntry[]>(qk.entries(sessionId), (d) => upsertEntry(d, e));
  if (appended && endsStream(e)) endTail(qc, sessionId);
  // A finished tool step may have edited the branch.
  const session = cachedSession(qc, sessionId);
  if (session && e.kind === "tool" && completedSteps(e) > completedSteps(before)) workMoved(qc, session);
}

/** What a plugin brings shows up all over: views, actions, events, models, skills. */
export function pluginsChanged(qc: QueryClient) {
  invalidate(qc, keysForTopic("plugins", ""));
}

/** The main Bot may have changed anything while it set something up. */
export function setUpFurther(qc: QueryClient) {
  invalidate(qc, keysForTopic("setup", ""));
}

/**
 * Applies one `/api/live` data frame to the query cache. A `snapshot` whose
 * `data` is null means what was read before may be out of date: the topic's
 * resources are refetched over HTTP.
 */
export function applyLiveFrame(qc: QueryClient, frame: LiveDataFrame) {
  const { topic, op } = frame;
  const data = frame.data as unknown;
  const [kind, ...rest] = topic.split(":");
  const id = rest.join(":");

  if (op === "snapshot" && data == null) {
    invalidate(qc, keysForTopic(kind ?? "", id));
    return;
  }

  switch (kind) {
    case "tree":
    case "overview": {
      const key = kind === "tree" ? qk.tree : qk.overview;
      if ((op === "snapshot" || op === "upsert") && data && typeof data === "object" && !Array.isArray(data)) {
        if (kind === "tree") {
          // A Bot made, renamed or gone in another window or by another Bot.
          const bots = (tree: Tree | undefined) => JSON.stringify(tree?.agents.map(({ agent: a }) => [a.id, a.name, a.icon, a.color, a.paused]));
          if (bots(qc.getQueryData<Tree>(qk.tree)) !== bots(data as Tree)) invalidate(qc, [qk.agents]);
        }
        qc.setQueryData(key, data);
      } else {
        void qc.invalidateQueries({ queryKey: key });
      }
      return;
    }
    case "asks": {
      if (op === "snapshot" && Array.isArray(data)) {
        const asks = data as Ask[];
        qc.setQueryData<Items<Ask>>(qk.asks, { items: asks.filter((a) => a.state === "open") });
        // Only the open ones are listed: one answered meanwhile is still open here.
        invalidate(qc, [["ask"]]);
        asks.forEach((a) => patchAskEverywhere(qc, a));
      } else if ((op === "upsert" || op === "append") && data && typeof data === "object") {
        patchAskEverywhere(qc, data as Ask);
      } else if (op === "remove") {
        const askId = idOf(data);
        if (askId) removeAskEverywhere(qc, askId);
      }
      return;
    }
    case "sessions": {
      if (op === "snapshot" && data && typeof data === "object" && "items" in data) {
        qc.setQueryData<Items<Session>>(qk.sessions, { items: (data as Items<unknown>).items.filter(isSession) });
      } else if (op === "upsert" && data && typeof data === "object" && "session" in data) {
        const s = (data as { session: unknown }).session;
        if (isSession(s)) {
          noteSessionChange(qc, s);
          putSession(qc, s);
        }
      }
      return;
    }
    case "session": {
      if (!id) return;
      if (op === "remove") {
        const entryId = idOf(data);
        if (entryId) {
          qc.setQueryData<SessionEntry[]>(qk.entries(id), (d) => d?.filter((e) => e.id !== entryId));
        }
        return;
      }
      if (Array.isArray(data)) {
        const entries = (data as unknown[]).filter(isEntry);
        if (op === "snapshot") {
          qc.setQueryData<SessionEntry[]>(qk.entries(id), [...entries].sort((a, b) => a.seq - b.seq));
          qc.setQueryData(qk.olderCursor(id), null);
        } else {
          entries.forEach((e) => applyEntry(qc, id, e, op === "append"));
        }
        return;
      }
      if (isPartial(data)) {
        applyPartial(qc, id, data);
      } else if (isEntry(data)) {
        applyEntry(qc, id, data, op === "append");
      } else if (data && typeof data === "object" && "entry" in data && isEntry((data as { entry: unknown }).entry)) {
        // Server publishes changed entries as `upsert { entry }` (LiveEntryUpsert).
        applyEntry(qc, id, (data as { entry: SessionEntry }).entry);
      } else if (isSession(data)) {
        noteSessionChange(qc, data);
        putSession(qc, data);
        if (data.status !== "running") endTail(qc, id);
      } else if (data && typeof data === "object" && "session" in data) {
        // `{session}` upserts and the `{session, items}` snapshot (LiveSessionSnapshot).
        const d = data as { session?: unknown; items?: unknown[] };
        if (isSession(d.session)) {
          noteSessionChange(qc, d.session);
          putSession(qc, d.session);
          if (op === "snapshot") {
            // Conversations open every stream with `reset`; worker streams
            // have none, so theirs restart from what follows.
            const stale = d.session.kind === "conversation" && d.session.status === "running";
            qc.setQueryData<LiveTail>(qk.tail(id), stale ? { ...NO_TAIL, stale } : NO_TAIL);
          } else if (d.session.status !== "running") {
            endTail(qc, id);
          }
        }
        if (op === "snapshot" && Array.isArray(d.items)) {
          const fresh = d.items.filter(isEntry).sort((a, b) => a.seq - b.seq);
          // A message sent but not yet taken in is in no snapshot: keep its bubble.
          qc.setQueryData<SessionEntry[]>(qk.entries(id), (old) =>
            (old ?? []).filter(isProvisionalEntry).reduce(upsertEntry, fresh),
          );
          // A session snapshot is the whole timeline: nothing older is left to load.
          qc.setQueryData(qk.olderCursor(id), null);
        }
      }
      return;
    }
    case "tasks": {
      if (op === "snapshot" && data && typeof data === "object" && "items" in data) {
        const items = (data as Items<Task>).items;
        qc.setQueryData<Items<Task>>(qk.following, { items });
        invalidate(qc, [["tasks", "list"], ["task"]]);
      } else if (op === "upsert" && data && typeof data === "object" && "bot_id" in data) {
        putTask(qc, data as Task);
      }
      return;
    }
    case "outputs": {
      const at = data as { id?: string; session_id?: string } | null;
      if (at?.id) invalidate(qc, [qk.output(at.id)]);
      invalidate(qc, [at?.session_id ? qk.outputs(at.session_id) : ["outputs"]]);
      return;
    }
    case "memories": {
      const at = (data ?? {}) as { agent_id?: string; session_id?: string };
      if (at.agent_id) invalidate(qc, [qk.memories(at.agent_id), ["memory", at.agent_id]]);
      if (at.session_id) invalidate(qc, [qk.sessionMemories(at.session_id)]);
      return;
    }
    case "chats": {
      const at = (data ?? {}) as { agent_id?: string };
      invalidate(qc, [at.agent_id ? qk.chats(at.agent_id) : ["chats"]]);
      return;
    }
    case "plugins":
    case "setup":
    case "schedules":
    case "bindings":
    case "machines":
    case "projects": {
      invalidate(qc, keysForTopic(kind, idOf(data) ?? ""));
      return;
    }
    case "thing": {
      if (!id) return;
      if (data && typeof data === "object" && "lanes" in data) {
        // A trace for this thing: refresh every session trace that shows it.
        qc.setQueriesData<SessionTrace>({ queryKey: ["trace"] }, (d) =>
          d && d.thing.id === id ? { ...d, trace: data as SessionTrace["trace"] } : d,
        );
      } else if (data && typeof data === "object" && "trace" in data && "thing" in data) {
        const st = data as SessionTrace;
        qc.setQueriesData<SessionTrace>({ queryKey: ["trace"] }, (d) =>
          d && d.thing.id === id ? { ...d, thing: st.thing, trace: st.trace } : d,
        );
      } else if (data && typeof data === "object" && "status" in data) {
        // The server publishes the thing's view; its trace steps are refetched.
        qc.setQueryData(qk.thing(id), data);
        qc.setQueriesData<SessionTrace>({ queryKey: ["trace"] }, (d) =>
          d && d.thing.id === id ? { ...d, thing: data as SessionTrace["thing"] } : d,
        );
        void qc.invalidateQueries({
          queryKey: ["trace"],
          predicate: (q) => (q.state.data as SessionTrace | undefined)?.thing.id === id,
        });
      } else {
        invalidate(qc, keysForTopic("thing", id));
      }
      return;
    }
    default:
      return;
  }
}

function keysForTopic(kind: string, id: string): ReadonlyArray<readonly unknown[]> {
  switch (kind) {
    case "tree":
      return [qk.tree];
    case "overview":
      return [qk.overview];
    case "asks":
      return [qk.asks, ["ask"], qk.overview];
    case "sessions":
      return [qk.sessions];
    case "session":
      return [qk.session(id), qk.entries(id), qk.sessions];
    case "tasks":
      return [["tasks"], ["task"]];
    case "outputs":
      return [["outputs"], ["output"]];
    case "memories":
      return [["memories"], ["memory"], ["sessionMemories"]];
    case "bindings":
      return [qk.bindings, ["chats"]];
    case "chats":
    case "schedules":
    case "machines":
      return [[kind]];
    case "projects": {
      // Also said when a branch moved, was merged or is gone.
      const project = id ? [id] : [];
      return [qk.projects, ...["branches", "branchDiff", "branchStatus", "branchFiles", "branchFile"].map((read) => [read, ...project]), ["outputs"]];
    }
    case "plugins":
      return [["plugins"], ["plugin"], ["pluginSettings"], ["pluginAccounts"], ["channels"], qk.views, qk.actions, qk.events, qk.models, qk.skills, ["agentPlugins"], qk.workers];
    case "setup":
      return [["setup"], qk.agents, qk.tree, ["agent"], ["botHistory"], ["skillFile"], qk.bindings, qk.schedules, ...keysForTopic("plugins", "")];
    case "thing":
      return [qk.thing(id), ["trace"]];
    default:
      return [];
  }
}
