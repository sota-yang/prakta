import { useEffect, useEffectEvent, useRef } from "react";
import { queryOptions, useMutation, useMutationState, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, must } from "./client";
import { pluginsChanged, qk } from "./liveCache";
import type { ActionMode, AgentPlugin, PluginAccount, ViewData } from "./types";

/** Plugins' views on 今天 and on pages of their own. */
export function useViews() {
  return useQuery({ queryKey: qk.views, queryFn: async () => must(await api.GET("/api/views")), staleTime: 60_000 });
}

/** Plugins' views beside one conversation. */
export function useSessionViews(sessionId: string | null | undefined) {
  return useQuery({
    queryKey: qk.sessionViews(sessionId ?? ""),
    enabled: !!sessionId,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/views", { params: { path: { sessionId: sessionId! } } })),
  });
}

/** What a view shows now; `sessionId` for one beside a conversation. */
export function useViewData(viewId: string, sessionId?: string) {
  return useQuery({
    queryKey: ["viewData", viewId, sessionId ?? ""],
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
    queryFn: async () => {
      const data = sessionId
        ? must(await api.GET("/api/sessions/{sessionId}/views/{viewId}", { params: { path: { sessionId, viewId } } }))
        : must(await api.GET("/api/views/{viewId}", { params: { path: { viewId } } }));
      return data as unknown as ViewData;
    },
  });
}

export function useActions() {
  return useQuery({ queryKey: qk.actions, queryFn: async () => must(await api.GET("/api/actions")), staleTime: 60_000 });
}

/** What was run in a conversation, with what each run returned. */
export function useActionRuns(sessionId: string | null | undefined) {
  return useQuery({
    queryKey: qk.actionRuns(sessionId ?? ""),
    enabled: !!sessionId,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/action-runs", { params: { path: { sessionId: sessionId! } } })),
  });
}

interface ActionInput {
  actionId: string;
  input?: Record<string, unknown>;
  sessionId?: string;
}

const RUN_ACTION = ["runAction"];

/** Whether an action is being run with at least this input, also when it was started on a page left since. */
export function useRunningActions(): (actionId: string, input?: Record<string, unknown>) => boolean {
  const runs = useMutationState({
    filters: { mutationKey: RUN_ACTION, status: "pending" },
    select: (m) => m.state.variables as ActionInput,
  });
  return (actionId, input = {}) =>
    runs.some((r) => r.actionId === actionId && Object.entries(input).every(([key, value]) => JSON.stringify(r.input?.[key]) === JSON.stringify(value)));
}

export function useRunAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: RUN_ACTION,
    mutationFn: async ({ actionId, input, sessionId }: ActionInput) =>
      must(
        await api.POST("/api/actions/{actionId}/run", {
          params: { path: { actionId } },
          body: { input: input ?? {}, ...(sessionId ? { session_id: sessionId } : {}) },
        }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["viewData"] });
      void qc.invalidateQueries({ queryKey: ["actionRuns"] });
    },
  });
}

/** What plugins report and a Bot can be told to act on. */
export function usePluginEvents() {
  return useQuery({ queryKey: qk.events, queryFn: async () => must(await api.GET("/api/events")), staleTime: 60_000 });
}

/** What one Bot may use of each plugin, and its own values for the fields that have one per Bot. */
export const agentPluginsQuery = (agentId: string) =>
  queryOptions({
    queryKey: qk.agentPlugins(agentId),
    queryFn: async () => must(await api.GET("/api/agents/{agentId}/plugins", { params: { path: { agentId } } })),
  });

export function useAgentPlugins(agentId: string | null | undefined) {
  return useQuery({ ...agentPluginsQuery(agentId ?? ""), enabled: !!agentId });
}

export function useSetAgentPlugin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      agentId,
      pluginId,
      ...body
    }: {
      agentId: string;
      pluginId: string;
      on?: boolean;
      actions?: Record<string, ActionMode>;
      values?: Record<string, unknown>;
    }) =>
      must(
        await api.PATCH("/api/agents/{agentId}/plugins/{pluginId}", { params: { path: { agentId, pluginId } }, body }),
      ),
    onSuccess: (plugin, { agentId }) =>
      qc.setQueryData<{ items: AgentPlugin[] }>(qk.agentPlugins(agentId), (d) =>
        d ? { items: d.items.map((p) => (p.plugin_id === plugin.plugin_id ? plugin : p)) } : d,
      ),
  });
}

export function useReloadPlugin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (pluginId: string) =>
      must(await api.POST("/api/plugins/{pluginId}/reload", { params: { path: { pluginId } } })),
    onSuccess: () => pluginsChanged(qc),
  });
}

type Accounts = { items: PluginAccount[] };

/** The accounts a plugin signs in to. Each service is asked how it stands, which can take a while. */
export function usePluginAccounts(pluginId: string, { enabled = true } = {}) {
  return useQuery({
    queryKey: qk.pluginAccounts(pluginId),
    enabled,
    staleTime: 60_000,
    queryFn: async (): Promise<Accounts> => must(await api.GET("/api/plugins/{pluginId}/accounts", { params: { path: { pluginId } } })),
  });
}

const putAccount = (qc: QueryClient, pluginId: string, now: PluginAccount) =>
  qc.setQueryData<Accounts>(qk.pluginAccounts(pluginId), (d) => d && { items: d.items.map((a) => (a.name === now.name ? now : a)) });

export function useSignIn(pluginId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (accountName: string) =>
      must(await api.POST("/api/plugins/{pluginId}/accounts/{accountName}/sign-in", { params: { path: { pluginId, accountName } } })),
    onSuccess: (now) => {
      putAccount(qc, pluginId, now);
      if (now.sign_in?.state === "done") pluginsChanged(qc);
    },
  });
}

export function useCancelSignIn(pluginId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (accountName: string) =>
      must(await api.DELETE("/api/plugins/{pluginId}/accounts/{accountName}/sign-in", { params: { path: { pluginId, accountName } } })),
    onSuccess: (now) => putAccount(qc, pluginId, now),
  });
}

const readAccount = async (pluginId: string, accountName: string) =>
  must(await api.GET("/api/plugins/{pluginId}/accounts/{accountName}", { params: { path: { pluginId, accountName } } }));

/** Asks the service once more how an account stands. */
export function useCheckAccount(pluginId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accountName: string) => readAccount(pluginId, accountName),
    onSuccess: (now) => putAccount(qc, pluginId, now),
  });
}

/** Looks after a sign-in until the owner confirmed it or it failed, wherever it was started. */
export function useFollowSignIn(pluginId: string, account: PluginAccount, ended: (now: PluginAccount) => void) {
  const qc = useQueryClient();
  const state = account.sign_in?.state;
  const underWay = state === "starting" || state === "waiting";
  const was = useRef(underWay);
  const tell = useEffectEvent(() => {
    ended(account);
    pluginsChanged(qc);
  });
  useEffect(() => {
    if (was.current && !underWay) tell();
    was.current = underWay;
  }, [underWay]);
  useQuery({
    queryKey: [...qk.pluginAccounts(pluginId), account.name],
    enabled: underWay,
    refetchInterval: 2000,
    gcTime: 0,
    queryFn: async () => {
      const now = await readAccount(pluginId, account.name);
      putAccount(qc, pluginId, now);
      return now;
    },
  });
}

/** What is off and would work right away. Every plugin is asked, which can take a while: once per visit. */
export function useFoundPlugins() {
  return useQuery({ queryKey: qk.foundPlugins, staleTime: Infinity, gcTime: 0, queryFn: async () => must(await api.GET("/api/plugins/found")) });
}

/** Turns a plugin on when it works as it is set up now; says what is in the way otherwise. */
export function useConnectPlugin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (pluginId: string) =>
      must(await api.POST("/api/plugins/{pluginId}/connect", { params: { path: { pluginId } } })),
    onSuccess: () => pluginsChanged(qc),
  });
}
