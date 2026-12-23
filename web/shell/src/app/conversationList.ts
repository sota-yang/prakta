import type { Agent, SessionStatus, Tree, TreeAgentSession, TreeProjectBranch } from "../api/types";
import { workspaceKey, workspaceRouteBranch, type ViewKey } from "./router";

export type ListGrouping = "time" | "project" | "assistant";

/** One conversation of the sidebar: a chat with an assistant, or a coding task on its branch. */
export interface ConversationRow {
  id: string;
  /** The view it opens, focused on `sessionId` when one view holds several. */
  key: ViewKey;
  sessionId?: string;
  kind: "main" | "chat" | "scheduled" | "task";
  title: string;
  status: SessionStatus;
  unread: boolean;
  at: string;
  today: boolean;
  /** The newest run: what the row's menu and read state act on. */
  session: TreeAgentSession;
  agent?: Agent;
  workspace?: { projectId: string; branch: TreeProjectBranch; sessions: TreeAgentSession[] };
}

export interface ConversationGroup {
  id: string;
  label: string;
  rows: ConversationRow[];
  /** Only this group speaks in amber. */
  needsYou?: boolean;
  projectId?: string;
  agent?: Agent;
  workerId?: string;
  /** Branches with no conversation yet, folded under their project. */
  emptyWorkspaces?: TreeProjectBranch[];
  /** Starts folded to its header. */
  folded?: boolean;
}

type OnScreen = ((sessionId: string) => boolean) | undefined;

const runsOf = (b: TreeProjectBranch): TreeAgentSession[] =>
  b.sessions?.length ? b.sessions : b.session ? [b.session] : [];

/** What a branch's work is called: the owner's name for it, else its newest conversation's, else the branch. */
export function workspaceLabel(branch: TreeProjectBranch): string {
  return branch.title || runsOf(branch)[0]?.title || branch.name;
}

function statusOf(sessions: readonly TreeAgentSession[]): SessionStatus {
  return (
    sessions.find((s) => s.status === "waiting")?.status ??
    sessions.find((s) => s.status === "running")?.status ??
    sessions[0]!.status
  );
}

function row(
  over: Pick<ConversationRow, "id" | "key" | "kind" | "title"> & Partial<ConversationRow>,
  sessions: TreeAgentSession[],
  onScreen: OnScreen,
): ConversationRow {
  return {
    status: statusOf(sessions),
    unread: sessions.some((s) => !!s.unread && !onScreen?.(s.id)),
    at: sessions.reduce((max, s) => ((s.updated_at ?? "") > max ? s.updated_at! : max), ""),
    today: sessions.some((s) => !!s.today),
    session: sessions[0]!,
    ...over,
  };
}

/** Every conversation of the tree as one list, newest first. */
export function conversationRows(tree: Tree, onScreen?: OnScreen): ConversationRow[] {
  const rows: ConversationRow[] = [];
  for (const { agent, dm, sessions, scheduled_sessions } of tree.agents) {
    const chat = (s: TreeAgentSession, kind: ConversationRow["kind"], title = s.title) =>
      rows.push(row({ id: s.id, key: `s:${s.id}`, kind, title, agent }, [s], onScreen));
    if (dm) chat(dm, "main", agent.name);
    for (const s of sessions) chat(s, "chat");
    for (const s of scheduled_sessions ?? []) chat(s, "scheduled");
  }
  for (const { project, branches } of tree.projects) {
    for (const branch of branches) {
      const sessions = runsOf(branch);
      if (!sessions.length) continue;
      const key = workspaceKey(project.id, workspaceRouteBranch(branch));
      const task = (runs: TreeAgentSession[], title: string, sessionId?: string) =>
        rows.push(
          row(
            { id: sessionId ?? branch.id, key, sessionId, kind: "task", title, workspace: { projectId: project.id, branch, sessions: runs } },
            runs,
            onScreen,
          ),
        );
      // Runs on one branch are one piece of work; runs in the owner's own checkout are unrelated reads.
      if (branch.main_checkout) for (const s of sessions) task([s], s.title, s.id);
      else task(sessions, workspaceLabel(branch));
    }
  }
  return rows.sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
}

const isLive = (r: ConversationRow) => r.status === "waiting" || r.status === "running";

/** Rows with something to look at, plus the one on screen so opening it does not drop it. */
export function withNews(rows: ConversationRow[], onScreen?: OnScreen): ConversationRow[] {
  return rows.filter((r) => r.unread || isLive(r) || !!onScreen?.(r.session.id));
}

const dayStart = (iso: string): number => {
  const d = new Date(iso);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
};

/**
 * 需要你 / 进行中 / 今天 / 昨天 / 更早. Which day is today is the server's
 * word (`today` on a row), so a browser in another time zone agrees with it.
 */
export function groupByTime(rows: ConversationRow[], now: Date = new Date()): ConversationGroup[] {
  const newestToday = rows.find((r) => r.today && r.at)?.at;
  const today = dayStart(newestToday ?? now.toISOString());
  const quietRuns = rows.filter((r) => r.kind === "scheduled" && !isLive(r) && !r.unread);
  const rest = rows.filter((r) => !isLive(r) && !quietRuns.includes(r));
  const daysAgo = (r: ConversationRow) =>
    r.today ? 0 : r.at ? Math.max(1, Math.round((today - dayStart(r.at)) / 86_400_000)) : Infinity;
  // Running rows change every few seconds: keep them in a fixed order rather than the newest first.
  const byId = (a: ConversationRow, b: ConversationRow) => (a.id < b.id ? -1 : 1);
  return [
    { id: "needs-you", label: "需要你", needsYou: true, rows: rows.filter((r) => r.status === "waiting") },
    { id: "running", label: "进行中", rows: rows.filter((r) => r.status === "running").sort(byId) },
    { id: "today", label: "今天", rows: rest.filter((r) => daysAgo(r) === 0) },
    { id: "yesterday", label: "昨天", rows: rest.filter((r) => daysAgo(r) === 1) },
    { id: "earlier", label: "更早", rows: rest.filter((r) => daysAgo(r) > 1) },
    { id: "scheduled", label: "定时运行", rows: quietRuns, folded: true },
  ].filter((g) => g.rows.length > 0);
}

const liveFirst = (rows: ConversationRow[]) => {
  const rank = (r: ConversationRow) => (r.status === "waiting" ? 0 : r.status === "running" ? 1 : 2);
  return [...rows].sort((a, b) => rank(a) - rank(b));
};

/** One group per project with its branches, then every chat under 聊天. */
export function groupByProject(rows: ConversationRow[], tree: Tree): ConversationGroup[] {
  const projects = tree.projects.map(({ project, branches }) => ({
    id: `project:${project.id}`,
    label: project.id,
    projectId: project.id,
    rows: liveFirst(rows.filter((r) => r.workspace?.projectId === project.id)),
    emptyWorkspaces: branches.filter((b) => !runsOf(b).length),
  }));
  const chats = rows.filter((r) => !r.workspace);
  return [
    ...projects,
    ...(chats.length ? [{ id: "chats", label: "聊天", rows: liveFirst(chats) }] : []),
  ];
}

/** One group per assistant, then one per coding agent. */
export function groupByAssistant(rows: ConversationRow[], tree: Tree): ConversationGroup[] {
  const workers = [...new Set(rows.flatMap((r) => (r.workspace && r.session.worker ? [r.session.worker] : [])))];
  const mainFirst = (list: ConversationRow[]) => [
    ...list.filter((r) => r.kind === "main"),
    ...liveFirst(list.filter((r) => r.kind !== "main")),
  ];
  return [
    ...tree.agents.map(({ agent }) => ({
      id: `assistant:${agent.id}`,
      label: agent.name,
      agent,
      rows: mainFirst(rows.filter((r) => r.agent?.id === agent.id)),
    })),
    ...workers.map((workerId) => ({
      id: `worker:${workerId}`,
      label: workerId,
      workerId,
      rows: liveFirst(rows.filter((r) => r.workspace && r.session.worker === workerId)),
    })),
  ];
}

export function groupConversations(
  rows: ConversationRow[],
  tree: Tree,
  grouping: ListGrouping,
): ConversationGroup[] {
  if (grouping === "project") return groupByProject(rows, tree);
  if (grouping === "assistant") return groupByAssistant(rows, tree);
  return groupByTime(rows);
}
