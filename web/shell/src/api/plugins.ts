import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, must } from "./client";
import { qk } from "./liveCache";
import type { ActionMode, AgentPlugin, ViewData } from "./types";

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

export function useRunAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ actionId, input, sessionId }: { actionId: string; input?: Record<string, unknown>; sessionId?: string }) =>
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
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
      void qc.invalidateQueries({ queryKey: ["plugin"] });
    },
  });
}
