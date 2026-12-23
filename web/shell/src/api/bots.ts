import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";
import type { AgentCreate } from "./types";

function useBotsChange<Vars, Out>(run: (vars: Vars) => Promise<Out>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => {
      for (const queryKey of [qk.agents, qk.tree, ["agent"], qk.bindings, qk.schedules]) void qc.invalidateQueries({ queryKey });
    },
  });
}

export function useCreateBot() {
  return useBotsChange(async (body: AgentCreate) => must(await api.POST("/api/agents", { body })));
}

export function useCopyBot() {
  return useBotsChange(async ({ id, name }: { id: string; name?: string }) =>
    must(await api.POST("/api/agents/{agentId}/copy", { params: { path: { agentId: id } }, body: name ? { name } : {} })),
  );
}

/** Its conversations stay; its chats and unfinished tasks go to the main Bot. */
export function useDeleteBot() {
  return useBotsChange(async (id: string) => done(await api.DELETE("/api/agents/{agentId}", { params: { path: { agentId: id } } })));
}

export interface Said {
  by: "owner" | "bot";
  text: string;
}

/** What the Bot would answer, outside any conversation and without doing anything. */
export function useTryBot() {
  return useMutation({
    mutationFn: async ({ id, ...body }: { id: string; persona?: string; said: Said[] }) =>
      must(await api.POST("/api/agents/{agentId}/trial", { params: { path: { agentId: id } }, body })).text,
  });
}

/** Its instructions with a wish worked in; nothing is saved. */
export function useRewordBot() {
  return useMutation({
    mutationFn: async ({ id, ...body }: { id: string; wish: string; persona?: string }) =>
      must(await api.POST("/api/agents/{agentId}/reworded", { params: { path: { agentId: id } }, body })).persona,
  });
}

/** What was changed in a Bot's files, latest first. */
export function useBotHistory(id: string) {
  return useQuery({
    queryKey: ["botHistory", id],
    queryFn: async () => must(await api.GET("/api/agents/{agentId}/history", { params: { path: { agentId: id } } })),
  });
}

export function useBotCommit(id: string, commitId: string | null | undefined) {
  return useQuery({
    queryKey: ["botHistory", id, commitId],
    enabled: !!commitId,
    staleTime: Infinity,
    queryFn: async () =>
      must(await api.GET("/api/agents/{agentId}/history/{commitId}", { params: { path: { agentId: id, commitId: commitId! } } })),
  });
}

export function useUndoBotChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, commitId }: { id: string; commitId: string }) =>
      must(await api.POST("/api/agents/{agentId}/history/{commitId}/undo", { params: { path: { agentId: id, commitId } } })),
    onSuccess: (bot) => {
      qc.setQueryData(qk.agent(bot.id), bot);
      for (const queryKey of [["botHistory", bot.id], qk.agents, qk.tree, qk.memories(bot.id), ["memory", bot.id], qk.skills]) {
        void qc.invalidateQueries({ queryKey });
      }
    },
  });
}
