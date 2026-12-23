import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";

/** What a Bot remembers; `q` searches titles and texts. */
export function useMemories(agentId: string | null | undefined, q = "") {
  return useQuery({
    queryKey: [...qk.memories(agentId ?? ""), q],
    enabled: !!agentId,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      must(
        await api.GET("/api/agents/{agentId}/memories", {
          params: { path: { agentId: agentId! }, query: q ? { q } : {} },
        }),
      ),
  });
}

export function useMemory(agentId: string, file: string | null | undefined) {
  return useQuery({
    queryKey: qk.memory(agentId, file ?? ""),
    enabled: !!file,
    queryFn: async () =>
      must(
        await api.GET("/api/agents/{agentId}/memories/{file}", { params: { path: { agentId, file: file! } } }),
      ),
  });
}

/** Memories a task read or wrote. */
export function useSessionMemories(sessionId: string | null | undefined) {
  return useQuery({
    queryKey: qk.sessionMemories(sessionId ?? ""),
    enabled: !!sessionId,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/memories", { params: { path: { sessionId: sessionId! } } })),
  });
}

function useMemoryChange<Vars extends { agentId: string }, Out>(run: (vars: Vars) => Promise<Out>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (_out, { agentId }) => {
      for (const queryKey of [qk.memories(agentId), ["memory", agentId], ["sessionMemories"], ["agentFile", agentId]]) {
        void qc.invalidateQueries({ queryKey });
      }
    },
  });
}

export function useSaveMemory() {
  return useMemoryChange(async ({ agentId, file, ...body }: { agentId: string; file: string; text?: string; title?: string }) =>
    must(await api.PATCH("/api/agents/{agentId}/memories/{file}", { params: { path: { agentId, file } }, body })),
  );
}

export function useForgetMemories() {
  return useMemoryChange(async ({ agentId, files }: { agentId: string; files: string[] }) =>
    must(await api.POST("/api/agents/{agentId}/forgotten-memories", { params: { path: { agentId } }, body: { files } })),
  );
}

/** Of memories that contradict each other, keep this one. */
export function useKeepMemory() {
  return useMemoryChange(async ({ agentId, file }: { agentId: string; file: string }) =>
    must(await api.POST("/api/agents/{agentId}/memories/{file}/keep", { params: { path: { agentId, file } } })),
  );
}

/** What every Bot knows about the owner (`USER.md`). */
export function useOwnerProfile() {
  return useQuery({ queryKey: qk.ownerProfile, queryFn: async () => must(await api.GET("/api/owner/profile")) });
}

export function useSaveOwnerProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (content: string) => must(await api.PUT("/api/owner/profile", { body: { content } })),
    onSuccess: (profile) => qc.setQueryData(qk.ownerProfile, profile),
  });
}

/** A Bot's memory becomes something every Bot knows. */
export function useShareMemory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ agentId, file, line }: { agentId: string; file: string; line: string }) => {
      const now = must(await api.GET("/api/owner/profile")).body_md.trimEnd();
      const profile = must(await api.PUT("/api/owner/profile", { body: { content: `${now}\n- ${line}\n` } }));
      done(await api.DELETE("/api/agents/{agentId}/memories/{file}", { params: { path: { agentId, file } } }));
      return profile;
    },
    onSuccess: (profile, { agentId }) => {
      qc.setQueryData(qk.ownerProfile, profile);
      void qc.invalidateQueries({ queryKey: qk.memories(agentId) });
    },
  });
}
