import type { QueryClient } from "@tanstack/react-query";
import type {
  AgentThings,
  Ask,
  LiveDataFrame,
  Overview,
  Session,
  SessionEntry,
  SessionTrace,
  Tree,
} from "./types";

/** Query keys shared by the hooks and the live reducer. */
export const qk = {
  auth: ["auth"] as const,
  tree: ["tree"] as const,
  overview: ["overview"] as const,
  asks: ["asks"] as const,
  sessions: ["sessions"] as const,
  ask: (id: string) => ["ask", id] as const,
  session: (id: string) => ["session", id] as const,
  entries: (id: string) => ["entries", id] as const,
  /** Cursor of the page before the oldest cached entry; null when the cache starts at the first. */
  olderCursor: (id: string) => ["olderCursor", id] as const,
  tail: (id: string) => ["tail", id] as const,
  trace: (sessionId: string) => ["trace", sessionId] as const,
  thing: (id: string) => ["thing", id] as const,
  diff: (sessionId: string) => ["diff", sessionId] as const,
  panels: (sessionId: string) => ["panels", sessionId] as const,
  panel: (sessionId: string, panelId: string) => ["panel", sessionId, panelId] as const,
  file: (sessionId: string, path: string) => ["file", sessionId, path] as const,
  preview: (sessionId: string) => ["preview", sessionId] as const,
  cards: ["cards"] as const,
  workers: ["workers"] as const,
  models: ["models"] as const,
  agents: ["agents"] as const,
  agentThings: (id: string) => ["agentThings", id] as const,
  agentFiles: (id: string) => ["agentFiles", id] as const,
  agentFile: (id: string, fileId: string) => ["agentFile", id, fileId] as const,
  agentFileHistory: (id: string, fileId: string) => ["agentFileHistory", id, fileId] as const,
  agent: (id: string) => ["agent", id] as const,
  sessionContext: (id: string) => ["sessionContext", id] as const,
  machines: ["machines"] as const,
  projects: ["projects"] as const,
  generalSettings: ["generalSettings"] as const,
  appearanceSettings: ["appearanceSettings"] as const,
  about: ["about"] as const,
  usage: ["usage"] as const,
  skills: ["skills"] as const,
  skill: (id: string) => ["skill", id] as const,
  skillFile: (id: string, path: string) => ["skillFile", id, path] as const,
  plugin: (id: string) => ["plugin", id] as const,
  pluginSettings: (id: string) => ["pluginSettings", id] as const,
  marketSources: ["marketSources"] as const,
  marketEntries: ["marketEntries"] as const,
  marketEntry: (id: string) => ["marketEntry", id] as const,
  schedules: ["schedules"] as const,
  bindings: ["bindings"] as const,
};

type Items<T> = { items: T[] };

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
      p.text !== real.text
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
      r.text === provisional.text &&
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
 * One ask lives in several resources (asks list, overview, agent things, PR,
 * the ask itself). Writing it here is what makes an answer given anywhere
 * show everywhere.
 */
export function patchAskEverywhere(qc: QueryClient, ask: Ask) {
  qc.setQueryData<Ask>(qk.ask(ask.id), ask);
  qc.setQueryData<Items<Ask>>(qk.asks, (d) => (d ? { ...d, items: replaceAsk(d.items, ask, false) } : d));
  qc.setQueryData<Overview>(qk.overview, (d) => {
    if (!d) return d;
    const open = replaceAsk(d.open_asks, ask, false);
    if (open === d.open_asks) return d;
    return {
      ...d,
      open_asks: open,
      figures: d.figures.map((f) => (f.key === "wait" ? { ...f, value: open.length } : f)),
    };
  });
  qc.setQueriesData<AgentThings>({ queryKey: ["agentThings"] }, (d) =>
    d ? { ...d, asks: replaceAsk(d.asks ?? [], ask, false) } : d,
  );
}

function removeAskEverywhere(qc: QueryClient, id: string) {
  qc.setQueryData<Items<Ask>>(qk.asks, (d) => (d ? { ...d, items: d.items.filter((a) => a.id !== id) } : d));
  qc.setQueryData<Overview>(qk.overview, (d) => {
    if (!d) return d;
    const open = d.open_asks.filter((a) => a.id !== id);
    return {
      ...d,
      open_asks: open,
      figures: d.figures.map((f) => (f.key === "wait" ? { ...f, value: open.length } : f)),
    };
  });
  qc.setQueriesData<AgentThings>({ queryKey: ["agentThings"] }, (d) =>
    d ? { ...d, asks: (d.asks ?? []).filter((a) => a.id !== id) } : d,
  );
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

/** What a session's branch shows: refetched when its work moves on. */
const branchKeys = (id: string) => [qk.diff(id), ["panel", id], ["file", id], qk.preview(id)];

/** A session's status or line counts changed: its branch views and the
 *  agents' "当前事项" lists are out of date. Call before writing `s`. */
function noteSessionChange(qc: QueryClient, s: Session) {
  const before = qc.getQueryData<Session>(qk.session(s.id)) ?? qc.getQueryData<Items<Session>>(qk.sessions)?.items.find((x) => x.id === s.id);
  if (!before) return;
  const moved = before.status !== s.status || JSON.stringify(before.changes ?? null) !== JSON.stringify(s.changes ?? null);
  if (moved) invalidate(qc, [...branchKeys(s.id), ["agentThings"]]);
}

const completedSteps = (e: SessionEntry | undefined) => (e?.tools ?? []).filter((t) => t.status === "completed").length;

function applyEntry(qc: QueryClient, sessionId: string, e: SessionEntry, appended = false) {
  const before = qc.getQueryData<SessionEntry[]>(qk.entries(sessionId))?.find((x) => x.id === e.id);
  qc.setQueryData<SessionEntry[]>(qk.entries(sessionId), (d) => upsertEntry(d, e));
  if (appended && endsStream(e)) endTail(qc, sessionId);
  // A finished tool step may have edited the branch.
  if (e.kind === "tool" && completedSteps(e) > completedSteps(before)) invalidate(qc, branchKeys(sessionId));
}

/** Overview counts moved (something finished, started or got asked): the
 *  cards (PRs, usage) may have too. */
function overviewMoved(before: Overview | undefined, next: Overview): boolean {
  if (!before) return false;
  const count = (o: Overview) => [o.done_today?.length, o.running?.length, o.open_asks?.length].join(",");
  return count(before) !== count(next);
}

/**
 * Applies one `/api/live` data frame to the query cache. A `snapshot` whose
 * `data` is null means the server may have missed changes: the topic's
 * resources are refetched over HTTP instead.
 */
export function applyLiveFrame(qc: QueryClient, frame: LiveDataFrame) {
  const { topic, op } = frame;
  const data = frame.data as unknown;
  const [kind, ...rest] = topic.split(":");
  const id = rest.join(":");

  if (op === "snapshot" && data == null) {
    for (const key of keysForTopic(kind ?? "", id)) void qc.invalidateQueries({ queryKey: key });
    return;
  }

  switch (kind) {
    case "tree":
    case "overview": {
      const key = kind === "tree" ? qk.tree : qk.overview;
      if ((op === "snapshot" || op === "upsert") && data && typeof data === "object" && !Array.isArray(data)) {
        if (kind === "overview" && overviewMoved(qc.getQueryData<Overview>(qk.overview), data as Overview)) {
          invalidate(qc, [qk.cards]);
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
        for (const key of keysForTopic("thing", id)) void qc.invalidateQueries({ queryKey: key });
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
      return [qk.overview, qk.cards];
    case "asks":
      return [qk.asks, ["ask"], qk.overview, ["agentThings"]];
    case "sessions":
      return [qk.sessions];
    case "session":
      return [qk.session(id), qk.entries(id), qk.diff(id), ["panel", id], qk.sessions];
    case "thing":
      return [qk.thing(id), ["trace"]];
    default:
      return [];
  }
}
