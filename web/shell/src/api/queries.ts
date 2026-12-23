import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, authState, must } from "./client";
import { patchAskEverywhere, patchUnread, putSession, qk, upsertEntry, type LiveTail } from "./liveCache";
import type {
  AppearanceUpdate,
  Ask,
  AskAnswer,
  BindingCreate,
  Effort,
  PanelData,
  ProjectCreate,
  ScheduleCreate,
  ScheduleUpdate,
  SessionCreate,
  TaskCreate,
  SessionEntry,
  WorkerUpdate,
} from "./types";

/* ------------------------------- reads ------------------------------- */

export function useAuthSession() {
  return useQuery({
    queryKey: qk.auth,
    queryFn: async () => {
      const r = await api.GET("/api/auth/session");
      if (r.response.status === 401) {
        authState.set("out");
        return { authenticated: false, owner: null };
      }
      const data = must(r);
      authState.set(data.authenticated ? "in" : "out");
      return data;
    },
    staleTime: Infinity,
    retry: false,
  });
}

export function useTree() {
  return useQuery({ queryKey: qk.tree, queryFn: async () => must(await api.GET("/api/tree")) });
}

export function useOverview() {
  return useQuery({ queryKey: qk.overview, queryFn: async () => must(await api.GET("/api/overview")) });
}

export function useOpenAsks() {
  return useQuery({
    queryKey: qk.asks,
    queryFn: async () => must(await api.GET("/api/asks", { params: { query: { state: "open" } } })),
  });
}

/** One ask, seeded from any list that already holds it. */
export function useAsk(id: string | null | undefined) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.ask(id ?? ""),
    enabled: !!id,
    queryFn: async () => must(await api.GET("/api/asks/{askId}", { params: { path: { askId: id! } } })),
    initialData: () => (id ? findCachedAsk(qc, id) : undefined),
  });
}

/** One ask known only by id (a search hit): from any cached list, else the server. */
export function fetchAsk(qc: QueryClient, id: string): Promise<Ask> {
  return qc.ensureQueryData({
    queryKey: qk.ask(id),
    queryFn: async () => findCachedAsk(qc, id) ?? must(await api.GET("/api/asks/{askId}", { params: { path: { askId: id } } })),
  });
}

function findCachedAsk(qc: QueryClient, id: string): Ask | undefined {
  const lists = [
    qc.getQueryData<{ items: Ask[] }>(qk.asks)?.items,
    qc.getQueryData<{ open_asks: Ask[] }>(qk.overview)?.open_asks,
  ];
  for (const l of lists) {
    const hit = l?.find((a) => a.id === id);
    if (hit) return hit;
  }
  return undefined;
}

/** Every session (the index behind chips, chains and the palette). */
export function useSessions() {
  return useQuery({ queryKey: qk.sessions, queryFn: async () => must(await api.GET("/api/sessions")) });
}

export function useSession(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.session(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}", { params: { path: { sessionId: id! } } })),
  });
}

const PAGE_LIMIT = 200;

/**
 * A session timeline in seq order: the newest page plus any older pages
 * already loaded above it (`useOlderEntries`, or a live snapshot).
 */
export function useSessionEntries(id: string | null | undefined) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.entries(id ?? ""),
    enabled: !!id,
    queryFn: async () => {
      const page = must(
        await api.GET("/api/sessions/{sessionId}/entries", {
          params: { path: { sessionId: id! }, query: { limit: PAGE_LIMIT } },
        }),
      );
      const fresh = page.items;
      // A refetch returns only the newest page: keep what is already loaded
      // above it, and its cursor, unless a gap separates the two.
      const old = qc.getQueryData<SessionEntry[]>(qk.entries(id!)) ?? [];
      const first = fresh[0]?.seq;
      const joined = first != null && old.some((e) => e.seq >= first);
      const kept = joined ? old.filter((e) => e.seq < first) : [];
      if (!kept.length) qc.setQueryData(qk.olderCursor(id!), page.prev_cursor ?? null);
      return [...kept, ...fresh];
    },
  });
}

/** Older timeline pages on demand: the cursor before the oldest loaded entry and a loader that prepends that page. */
export function useOlderEntries(id: string) {
  const qc = useQueryClient();
  const cursor = useQuery<string | null>({
    queryKey: qk.olderCursor(id),
    enabled: false,
    queryFn: () => null,
  }).data;
  const load = useMutation({
    mutationFn: async ({ before }: { before: string; beforePrepend?: () => void }) =>
      must(
        await api.GET("/api/sessions/{sessionId}/entries", {
          params: { path: { sessionId: id }, query: { before, limit: PAGE_LIMIT } },
        }),
      ),
    onSuccess: (page, { beforePrepend }) => {
      beforePrepend?.();
      qc.setQueryData<SessionEntry[]>(qk.entries(id), (d) => {
        const have = new Set((d ?? []).map((e) => e.id));
        return [...page.items.filter((e) => !have.has(e.id)), ...(d ?? [])].sort((a, b) => a.seq - b.seq);
      });
      qc.setQueryData(qk.olderCursor(id), page.prev_cursor ?? null);
    },
  });
  return { cursor: cursor ?? null, load };
}

/** The reply streaming into a session right now (written by live frames only). */
export function useLiveTail(id: string | null | undefined) {
  return useQuery<LiveTail>({
    queryKey: qk.tail(id ?? ""),
    enabled: false,
    queryFn: () => ({ said: "", thought: "" }),
  }).data;
}

/** One step of a tool entry whole, for a step the entry carries cut (`ToolCall.cut`). */
export function useToolCall(sessionId: string, seq: number, index: number) {
  return useQuery({
    queryKey: ["toolCall", sessionId, seq, index] as const,
    staleTime: Infinity,
    queryFn: async () =>
      must(
        await api.GET("/api/sessions/{sessionId}/entries/{seq}/tools/{index}", {
          params: { path: { sessionId, seq, index } },
        }),
      ),
  });
}

export function useSessionTrace(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.trace(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/trace", { params: { path: { sessionId: id! } } })),
  });
}

export function useSessionDiff(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.diff(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/diff", { params: { path: { sessionId: id! } } })),
  });
}

export async function listWorkspaceSessions(
  projectId: string,
  branch: string,
  cursor?: string | null,
) {
  return must(
    await api.GET("/api/projects/{projectId}/branches/{branchName}/sessions", {
      params: {
        path: { projectId, branchName: branch },
        query: { limit: 30, cursor: cursor ?? undefined },
      },
    }),
  );
}

/** A project branch's diff against its base, for the workspace when no live session exists. */
export function useBranchDiff(projectId: string | null | undefined, branch: string | null | undefined) {
  return useQuery({
    queryKey: ["branchDiff", projectId ?? "", branch ?? ""] as const,
    enabled: !!projectId && !!branch,
    queryFn: async () =>
      must(
        await api.GET("/api/projects/{projectId}/branches/{branchName}/diff", {
          params: { path: { projectId: projectId!, branchName: branch! } },
        }),
      ),
  });
}

/** A workspace's state against its base and its pull request (runs git and gh; not live). */
export function useBranchStatus(projectId: string | null | undefined, branch: string | null | undefined) {
  return useQuery({
    queryKey: branchStatusKey(projectId ?? "", branch ?? ""),
    enabled: !!projectId && !!branch,
    queryFn: async () =>
      must(
        await api.GET("/api/projects/{projectId}/branches/{branchName}/status", {
          params: { path: { projectId: projectId!, branchName: branch! } },
        }),
      ),
    retry: false,
  });
}

const branchStatusKey = (projectId: string, branch: string) => ["branchStatus", projectId, branch] as const;

/** A fresh status read outside a component (the delete confirmation). */
export async function fetchBranchStatus(projectId: string, branch: string) {
  return must(
    await api.GET("/api/projects/{projectId}/branches/{branchName}/status", {
      params: { path: { projectId, branchName: branch } },
    }),
  );
}

/** What a workspace action changed: the rail, its status and its diff. */
function invalidateWorkspace(qc: QueryClient, projectId: string, branch: string) {
  void qc.invalidateQueries({ queryKey: qk.tree });
  void qc.invalidateQueries({ queryKey: branchStatusKey(projectId, branch) });
  void qc.invalidateQueries({ queryKey: ["branchDiff", projectId, branch] });
}

type WorkspaceRef = { projectId: string; branch: string };

/** Set (or clear, with "") a workspace's display title; the git branch keeps its name. */
export function useRenameWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, branch, title }: WorkspaceRef & { title: string }) =>
      must(
        await api.PATCH("/api/projects/{projectId}/branches/{branchName}", {
          params: { path: { projectId, branchName: branch } },
          body: { title },
        }),
      ),
    onSuccess: (_r, v) => invalidateWorkspace(qc, v.projectId, v.branch),
  });
}

/** Stage everything in the worktree and commit it. */
export function useCommitBranch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, branch, message }: WorkspaceRef & { message: string }) =>
      must(
        await api.POST("/api/projects/{projectId}/branches/{branchName}/commit", {
          params: { path: { projectId, branchName: branch } },
          body: { message },
        }),
      ),
    onSuccess: (_r, v) => invalidateWorkspace(qc, v.projectId, v.branch),
  });
}

/** Push the branch and open its pull request. */
export function useOpenPullRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, branch }: WorkspaceRef) =>
      must(
        await api.POST("/api/projects/{projectId}/branches/{branchName}/pr", {
          params: { path: { projectId, branchName: branch } },
          body: {},
        }),
      ),
    onSuccess: (_r, v) => invalidateWorkspace(qc, v.projectId, v.branch),
  });
}

/** Delete a workspace's worktree and branch. */
export function useDeleteBranch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, branch }: WorkspaceRef) => {
      const r = await api.DELETE("/api/projects/{projectId}/branches/{branchName}", {
        params: { path: { projectId, branchName: branch } },
      });
      if (!r.response.ok) must(r as { data?: unknown; error?: unknown; response: Response });
    },
    onSuccess: (_r, v) => {
      invalidateWorkspace(qc, v.projectId, v.branch);
      void qc.invalidateQueries({ queryKey: qk.sessions });
      void qc.invalidateQueries({ queryKey: qk.projects });
    },
  });
}

/** The full worktree file tree of a branch (tracked + untracked), workspace-scoped. */
export function useBranchFilesTree(projectId: string | null | undefined, branch: string | null | undefined) {
  return useQuery({
    queryKey: ["branchFiles", projectId ?? "", branch ?? ""] as const,
    enabled: !!projectId && !!branch,
    queryFn: async () =>
      must(
        await api.GET("/api/projects/{projectId}/branches/{branchName}/files", {
          params: { path: { projectId: projectId!, branchName: branch! } },
        }),
      ),
  });
}

/** One file of a branch worktree with its sha256 fingerprint. */
export function useBranchFile(
  projectId: string | null | undefined,
  branch: string | null | undefined,
  path: string | null | undefined,
) {
  return useQuery({
    queryKey: ["branchFile", projectId ?? "", branch ?? "", path ?? ""] as const,
    enabled: !!projectId && !!branch && !!path,
    queryFn: async () =>
      must(
        await api.GET("/api/projects/{projectId}/branches/{branchName}/files/{path}", {
          params: { path: { projectId: projectId!, branchName: branch!, path: path! } },
        }),
      ),
  });
}

/** Save a branch file with optimistic sha compare-and-set (409 conflict on stale). */
export function useSaveBranchFileContent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (vars: {
      project: string;
      branch: string;
      path: string;
      content: string;
      baseSha?: string | null;
      force?: boolean;
    }) =>
      must(
        await api.PUT("/api/projects/{projectId}/branches/{branchName}/files/{path}", {
          params: { path: { projectId: vars.project, branchName: vars.branch, path: vars.path } },
          body: { content: vars.content, base_sha: vars.baseSha ?? null, force: vars.force ?? false },
        }),
      ),
    onSuccess: (file, vars) => {
      qc.setQueryData(["branchFile", vars.project, vars.branch, vars.path], file);
      void qc.invalidateQueries({ queryKey: ["branchFiles", vars.project, vars.branch] });
      void qc.invalidateQueries({ queryKey: ["branchDiff", vars.project, vars.branch] });
      void qc.invalidateQueries({ queryKey: qk.tree });
    },
  });
}

/** The plugin panels of a session's right pane. */
export function useSessionPanels(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.panels(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/panels", { params: { path: { sessionId: id! } } })),
  });
}

export function useSessionPanel(id: string | null | undefined, panelId: string | null | undefined) {
  return useQuery({
    queryKey: qk.panel(id ?? "", panelId ?? ""),
    enabled: !!id && !!panelId,
    queryFn: async () =>
      must(
        await api.GET("/api/sessions/{sessionId}/panels/{panelId}", {
          params: { path: { sessionId: id!, panelId: panelId! } },
        }),
      ) as unknown as PanelData,
  });
}

export function useSessionFile(id: string | null | undefined, path: string | null | undefined) {
  return useQuery({
    queryKey: qk.file(id ?? "", path ?? ""),
    enabled: !!id && !!path,
    queryFn: async () =>
      must(
        await api.GET("/api/sessions/{sessionId}/files/{path}", {
          params: { path: { sessionId: id!, path: path! } },
        }),
      ),
  });
}

export function useSessionPreview(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.preview(id ?? ""),
    enabled: !!id,
    retry: false,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/preview", { params: { path: { sessionId: id! } } })),
  });
}

export function useCards() {
  return useQuery({ queryKey: qk.cards, queryFn: async () => must(await api.GET("/api/cards")) });
}

export function useWorkers() {
  return useQuery({
    queryKey: qk.workers,
    queryFn: async () => must(await api.GET("/api/workers")),
    staleTime: 60_000,
  });
}

export function useModels() {
  return useQuery({
    queryKey: qk.models,
    queryFn: async () => must(await api.GET("/api/models")),
    staleTime: 60_000,
  });
}

export function useAgents() {
  return useQuery({
    queryKey: qk.agents,
    queryFn: async () => must(await api.GET("/api/agents")),
    staleTime: 60_000,
  });
}

export function useMachines() {
  return useQuery({
    queryKey: qk.machines,
    queryFn: async () => must(await api.GET("/api/machines")),
    staleTime: 60_000,
  });
}

export function useProjects() {
  return useQuery({
    queryKey: qk.projects,
    queryFn: async () => must(await api.GET("/api/projects")),
    staleTime: 60_000,
  });
}

/** The branches Prakta has in a project (each with its worktree). */
export function useProjectBranches(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ["branches", projectId ?? ""] as const,
    enabled: !!projectId,
    staleTime: 30_000,
    queryFn: async () =>
      must(await api.GET("/api/projects/{projectId}/branches", { params: { path: { projectId: projectId! } } })),
  });
}

/** Git repositories on a machine not yet added as projects (walks its home; can take a while). */
export function useRepoScan(machineId: string | null | undefined) {
  return useQuery({
    queryKey: ["repoScan", machineId ?? ""] as const,
    enabled: !!machineId,
    retry: false,
    staleTime: 60_000,
    queryFn: async () =>
      must(await api.GET("/api/projects/repo-scan", { params: { query: { machine_id: machineId! } } })),
  });
}

export function useAgentThings(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.agentThings(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/agents/{agentId}/things", { params: { path: { agentId: id! } } })),
  });
}

/** One Bot's profile: SOUL header fields plus its tools and what a turn loads. */
export function useAgentDetail(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.agent(id ?? ""),
    enabled: !!id,
    queryFn: async () => must(await api.GET("/api/agents/{agentId}", { params: { path: { agentId: id! } } })),
  });
}

/** The chats routed to one Bot. */
export function useAgentBindings(id: string | null | undefined) {
  return useQuery({
    queryKey: [...qk.bindings, "agent", id ?? ""] as const,
    enabled: !!id,
    queryFn: async () => must(await api.GET("/api/bindings", { params: { query: { agent_id: id! } } })),
    staleTime: 60_000,
  });
}

/** How full a conversation's last model call was; refetched as its status moves. */
export function useSessionContext(id: string | null | undefined, status?: string) {
  return useQuery({
    queryKey: [...qk.sessionContext(id ?? ""), status ?? ""] as const,
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/context", { params: { path: { sessionId: id! } } })),
  });
}

export function useAgentFiles(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.agentFiles(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/agents/{agentId}/files", { params: { path: { agentId: id! } } })),
  });
}

export function useAgentFile(id: string | null | undefined, fileId: string | null | undefined) {
  return useQuery({
    queryKey: qk.agentFile(id ?? "", fileId ?? ""),
    enabled: !!id && !!fileId,
    queryFn: async () =>
      must(
        await api.GET("/api/agents/{agentId}/files/{fileId}", {
          params: { path: { agentId: id!, fileId: fileId! } },
        }),
      ),
  });
}

export function useAgentFileHistory(id: string | null | undefined, fileId: string | null | undefined) {
  return useQuery({
    queryKey: qk.agentFileHistory(id ?? "", fileId ?? ""),
    enabled: !!id && !!fileId,
    queryFn: async () =>
      must(
        await api.GET("/api/agents/{agentId}/files/{fileId}/history", {
          params: { path: { agentId: id!, fileId: fileId! } },
        }),
      ),
  });
}

export function useAgentFileCommit(id: string, fileId: string, commitId: string) {
  return useQuery({
    queryKey: [...qk.agentFileHistory(id, fileId), commitId] as const,
    staleTime: Infinity,
    queryFn: async () =>
      must(
        await api.GET("/api/agents/{agentId}/files/{fileId}/history/{commitId}", {
          params: { path: { agentId: id, fileId, commitId } },
        }),
      ),
  });
}

export function useGeneralSettings() {
  return useQuery({ queryKey: qk.generalSettings, queryFn: async () => must(await api.GET("/api/settings/general")) });
}

export function useAppearanceSettings() {
  return useQuery({ queryKey: qk.appearanceSettings, queryFn: async () => must(await api.GET("/api/settings/appearance")) });
}

export function useAbout() {
  return useQuery({ queryKey: qk.about, queryFn: async () => must(await api.GET("/api/settings/about")) });
}

export function useUsage() {
  return useQuery({ queryKey: qk.usage, queryFn: async () => must(await api.GET("/api/usage")) });
}

export function useSkills() {
  return useQuery({ queryKey: qk.skills, queryFn: async () => must(await api.GET("/api/skills")), staleTime: 60_000 });
}

export function useSkillFile(skillId: string | null | undefined, path: string | null | undefined) {
  return useQuery({
    queryKey: qk.skillFile(skillId ?? "", path ?? ""),
    enabled: !!skillId && !!path,
    queryFn: async () =>
      must(
        await api.GET("/api/skills/{skillId}/files/{path}", {
          params: { path: { skillId: skillId!, path: path! } },
        }),
      ),
  });
}

export function usePlugin(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.plugin(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/plugins/{pluginId}", { params: { path: { pluginId: id! } } })),
  });
}

export function usePluginSettings(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.pluginSettings(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      must(await api.GET("/api/plugins/{pluginId}/settings", { params: { path: { pluginId: id! } } })),
  });
}

export function useMarketSources() {
  return useQuery({ queryKey: qk.marketSources, queryFn: async () => must(await api.GET("/api/market/sources")) });
}

export function useMarketEntries() {
  return useQuery({ queryKey: qk.marketEntries, queryFn: async () => must(await api.GET("/api/market/entries")), staleTime: 60_000 });
}

export function useSchedules() {
  return useQuery({ queryKey: qk.schedules, queryFn: async () => must(await api.GET("/api/schedules")), staleTime: 60_000 });
}

export function useBindings() {
  return useQuery({ queryKey: qk.bindings, queryFn: async () => must(await api.GET("/api/bindings")), staleTime: 60_000 });
}

/* ------------------------------- writes ------------------------------ */

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (token: string) => must(await api.POST("/api/auth/login", { body: { token } })),
    onSuccess: (session) => {
      qc.setQueryData(qk.auth, session);
      authState.set("in");
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    },
  });
}

export function useAnswerAsk() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ askId, answer }: { askId: string; answer: AskAnswer }) =>
      must(await api.POST("/api/asks/{askId}/answer", { params: { path: { askId } }, body: answer })),
    onSuccess: (result) => {
      patchAskEverywhere(qc, result.ask);
      for (const s of result.sessions ?? []) putSession(qc, s);
    },
  });
}

export function useSaveAskDraft() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ askId, draft }: { askId: string; draft: string }) =>
      must(await api.PATCH("/api/asks/{askId}", { params: { path: { askId } }, body: { draft } })),
    onSuccess: (ask) => patchAskEverywhere(qc, ask),
  });
}

export function useSendMessage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ sessionId, text }: { sessionId: string; text: string }) =>
      must(
        await api.POST("/api/sessions/{sessionId}/messages", {
          params: { path: { sessionId } },
          body: { text },
        }),
      ),
    onSuccess: (result, { sessionId }) => {
      qc.setQueryData<SessionEntry[]>(qk.entries(sessionId), (d) => upsertEntry(d, result.entry));
    },
  });
}

/** Change the model or effort of a coding conversation from its next message on. */
export function useUpdateSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ sessionId, body }: { sessionId: string; body: { model?: string | null; effort?: Effort | null } }) =>
      must(await api.PATCH("/api/sessions/{sessionId}", { params: { path: { sessionId } }, body })),
    onSuccess: (s) => putSession(qc, s),
  });
}

const targetQuery = (text: string) => ({
  queryKey: ["sessionTarget", text] as const,
  queryFn: async () => must(await api.POST("/api/sessions/target", { body: { text } })),
  staleTime: Infinity,
  retry: false,
});

/** Who should take a new conversation about `text`; the last suggestion stays while the next one is on its way. */
export function useSessionTarget(text: string) {
  return useQuery({ ...targetQuery(text), enabled: text.length > 0, placeholderData: keepPreviousData });
}

export function useFetchSessionTarget() {
  const qc = useQueryClient();
  return (text: string) => qc.fetchQuery(targetQuery(text));
}

export function useStopSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (sessionId: string) =>
      must(await api.POST("/api/sessions/{sessionId}/stop", { params: { path: { sessionId } } })),
    onSuccess: (s) => putSession(qc, s),
  });
}

export function useMarkRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ sessionId, read }: { sessionId: string; read: boolean }) =>
      must(await api.POST("/api/sessions/{sessionId}/read", { params: { path: { sessionId } }, body: { read } })),
    onMutate: ({ sessionId, read }) => patchUnread(qc, sessionId, !read),
    onSuccess: (s) => putSession(qc, s),
  });
}

export function useCreateSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SessionCreate) => must(await api.POST("/api/sessions", { body })),
    onSuccess: (s) => {
      putSession(qc, s);
      void qc.invalidateQueries({ queryKey: qk.tree });
      void qc.invalidateQueries({ queryKey: qk.overview });
    },
  });
}

export function useOpenTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: TaskCreate) => must(await api.POST("/api/tasks", { body })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.tree });
      void qc.invalidateQueries({ queryKey: qk.overview });
    },
  });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ProjectCreate) => must(await api.POST("/api/projects", { body })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.tree });
      void qc.invalidateQueries({ queryKey: qk.projects });
      void qc.invalidateQueries({ queryKey: ["repoScan"] });
    },
  });
}

/** A new branch workspace (branch + worktree) with no run in it. */
export function useCreateBranch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ projectId, name }: { projectId: string; name: string }) =>
      must(
        await api.POST("/api/projects/{projectId}/branches", {
          params: { path: { projectId } },
          body: { name, worktree: true },
        }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.tree }),
  });
}

/** Merge a branch into its base; a merge that went in removes the branch and its worktree. */
export function useMergeBranch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      projectId,
      branch,
      sessionId,
    }: {
      projectId: string;
      branch: string;
      sessionId?: string;
    }) =>
      must(
        await api.POST("/api/projects/{projectId}/branches/{branchName}/merge", {
          params: { path: { projectId, branchName: branch } },
          body: { strategy: "squash", deploy: false, session_id: sessionId },
        }),
      ),
    onSuccess: (result) => {
      if (!result.merged) return;
      void qc.invalidateQueries({ queryKey: qk.tree });
      void qc.invalidateQueries({ queryKey: qk.sessions });
      void qc.invalidateQueries({ queryKey: qk.overview });
      void qc.invalidateQueries({ queryKey: qk.projects });
    },
  });
}

export function useSearch(q: string) {
  return useQuery({
    queryKey: ["search", q],
    enabled: q.trim().length > 0,
    queryFn: async () => must(await api.GET("/api/search", { params: { query: { q } } })),
    staleTime: 10_000,
  });
}

export function usePlugins() {
  return useQuery({
    queryKey: ["plugins"],
    queryFn: async () => must(await api.GET("/api/plugins")),
    staleTime: 60_000,
  });
}

/* ------------------------------ mutations ----------------------------- */

/** Write any agent file (the close-tab save); `useSaveAgentFile` binds one file. */
export function useWriteAgentFile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ agentId, fileId, content }: { agentId: string; fileId: string; content: string }) =>
      must(
        await api.PUT("/api/agents/{agentId}/files/{fileId}", {
          params: { path: { agentId, fileId } },
          body: { content },
        }),
      ),
    onSuccess: (file, { agentId, fileId }) => {
      qc.setQueryData(qk.agentFile(agentId, fileId), file);
      void qc.invalidateQueries({ queryKey: qk.agentFileHistory(agentId, fileId) });
      void qc.invalidateQueries({ queryKey: qk.agentFiles(agentId) });
      void qc.invalidateQueries({ queryKey: qk.agents });
    },
  });
}

export function useSaveAgentFile(agentId: string, fileId: string) {
  const write = useWriteAgentFile();
  return {
    isPending: write.isPending,
    mutateAsync: (content: string) => write.mutateAsync({ agentId, fileId, content }),
  };
}

/** Schedule writes: an agent's own list and the schedules list refetch after each. */
function useScheduleWrite<V, R>(fn: (vars: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["agentThings"] });
      void qc.invalidateQueries({ queryKey: qk.schedules });
    },
  });
}

export function useCreateSchedule() {
  return useScheduleWrite(async (body: ScheduleCreate) => must(await api.POST("/api/schedules", { body })));
}

export function useUpdateSchedule() {
  return useScheduleWrite(async ({ id, body }: { id: string; body: ScheduleUpdate }) =>
    must(await api.PATCH("/api/schedules/{scheduleId}", { params: { path: { scheduleId: id } }, body })),
  );
}

export function useDeleteSchedule() {
  return useScheduleWrite(async (id: string) => {
    const r = await api.DELETE("/api/schedules/{scheduleId}", { params: { path: { scheduleId: id } } });
    if (!r.response.ok) must(r as { data?: unknown; error?: unknown; response: Response });
  });
}

export function useRevertAgentFile(agentId: string, fileId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (commitId: string) =>
      must(
        await api.POST("/api/agents/{agentId}/files/{fileId}/history/{commitId}/revert", {
          params: { path: { agentId, fileId, commitId } },
        }),
      ),
    onSuccess: (file) => {
      qc.setQueryData(qk.agentFile(agentId, fileId), file);
      void qc.invalidateQueries({ queryKey: qk.agentFileHistory(agentId, fileId) });
      void qc.invalidateQueries({ queryKey: qk.agentFiles(agentId) });
    },
  });
}

export function useUpdateAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ agentId, body }: { agentId: string; body: Record<string, unknown> }) =>
      must(await api.PATCH("/api/agents/{agentId}", { params: { path: { agentId } }, body: body as never })),
    onSuccess: (_data, { agentId }) => {
      void qc.invalidateQueries({ queryKey: qk.agents });
      void qc.invalidateQueries({ queryKey: qk.tree });
      void qc.invalidateQueries({ queryKey: qk.agent(agentId) });
    },
  });
}

export function useSaveGeneralSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Record<string, unknown>) => must(await api.PUT("/api/settings/general", { body: body as never })),
    onSuccess: (d) => qc.setQueryData(qk.generalSettings, d),
  });
}

export function useSaveAppearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AppearanceUpdate) => must(await api.PUT("/api/settings/appearance", { body })),
    onSuccess: (d) => qc.setQueryData(qk.appearanceSettings, d),
  });
}

export function useSetDefaultModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (model: string) => must(await api.PUT("/api/models/default", { body: { model } })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.models }),
  });
}

export function useSaveSkillFile(skillId: string, path: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (content: string) =>
      must(
        await api.PUT("/api/skills/{skillId}/files/{path}", {
          params: { path: { skillId, path } },
          body: { content },
        }),
      ),
    onSuccess: (file) => qc.setQueryData(qk.skillFile(skillId, path), file),
  });
}

export function useSetPluginEnabled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ pluginId, enabled }: { pluginId: string; enabled: boolean }) =>
      must(
        await api.POST(enabled ? "/api/plugins/{pluginId}/enable" : "/api/plugins/{pluginId}/disable", {
          params: { path: { pluginId } },
        }),
      ),
    onSuccess: (_d, vars) => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.plugin(vars.pluginId) });
    },
  });
}

export function useUpdatePlugin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (pluginId: string) =>
      must(await api.POST("/api/plugins/{pluginId}/update", { params: { path: { pluginId } } })),
    onSuccess: (_d, pluginId) => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.plugin(pluginId) });
      void qc.invalidateQueries({ queryKey: qk.marketEntries });
    },
  });
}

export function useUninstallPlugin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (pluginId: string) => {
      const r = await api.DELETE("/api/plugins/{pluginId}", { params: { path: { pluginId } } });
      if (!r.response.ok) must(r as { data?: unknown; error?: unknown; response: Response });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.marketEntries });
    },
  });
}

export function useSavePluginSettings(pluginId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Record<string, unknown>) =>
      must(await api.PUT("/api/plugins/{pluginId}/settings", { params: { path: { pluginId } }, body })),
    onSuccess: (d) => qc.setQueryData(qk.pluginSettings(pluginId), d),
  });
}

export function useInstallMarketEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (entryId: string) =>
      must(await api.POST("/api/market/entries/{entryId}/install", { params: { path: { entryId } } })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.marketEntries });
    },
  });
}

export function useAddMarketSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (repo: string) => must(await api.POST("/api/market/sources", { body: { repo } })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.marketSources }),
  });
}

/** A worker's default model / effort (its plugin's settings). */
export function useUpdateWorker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ workerId, body }: { workerId: string; body: WorkerUpdate }) =>
      must(await api.PATCH("/api/workers/{workerId}", { params: { path: { workerId } }, body })),
    onSuccess: (w) => {
      void qc.invalidateQueries({ queryKey: qk.workers });
      void qc.invalidateQueries({ queryKey: qk.models });
      if (w.plugin_id) void qc.invalidateQueries({ queryKey: qk.plugin(w.plugin_id) });
    },
  });
}

export function useCheckPluginUpdate(pluginId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      must(await api.POST("/api/plugins/{pluginId}/check-update", { params: { path: { pluginId } } })),
    onSuccess: (r) => {
      if (!r.update) return;
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.plugin(pluginId) });
    },
  });
}

export function useCreateMachine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name?: string; projects_root?: string; server_url?: string }) =>
      must(await api.POST("/api/machines", { body })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.machines }),
  });
}

export function useUpdateMachine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      machineId,
      body,
    }: {
      machineId: string;
      body: { name?: string; projects_root?: string; claude_config_dir?: string };
    }) =>
      must(
        await api.PATCH("/api/machines/{machineId}", {
          params: { path: { machineId } },
          body: body as never,
        }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.machines }),
  });
}

export function useInstallWorker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      machineId,
      workerId,
      upgrade,
    }: {
      machineId: string;
      workerId: string;
      upgrade?: boolean;
    }) =>
      must(
        await api.POST(
          upgrade
            ? "/api/machines/{machineId}/workers/{workerId}/upgrade"
            : "/api/machines/{machineId}/workers/{workerId}/install",
          { params: { path: { machineId, workerId } } },
        ),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.machines }),
  });
}

export function useUpdateBinding() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ bindingId, body }: { bindingId: string; body: Record<string, unknown> }) =>
      must(await api.PATCH("/api/bindings/{bindingId}", { params: { path: { bindingId } }, body: body as never })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.bindings });
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: qk.tree });
    },
  });
}

export function useChannels() {
  return useQuery({ queryKey: ["channels"] as const, queryFn: async () => must(await api.GET("/api/channels")), staleTime: 60_000 });
}

/** Chats a message came from without a binding, latest first. */
export function useUnboundChats() {
  return useQuery({
    queryKey: [...qk.bindings, "unbound"] as const,
    queryFn: async () => must(await api.GET("/api/bindings/unbound")),
    staleTime: 30_000,
  });
}

export function useCreateBinding() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: BindingCreate) => must(await api.POST("/api/bindings", { body })),
    onSuccess: () => {
      // The prefix covers the unbound list too: a chat bound since leaves it.
      void qc.invalidateQueries({ queryKey: qk.bindings });
      void qc.invalidateQueries({ queryKey: ["plugins"] });
    },
  });
}
