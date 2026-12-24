import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";

/** A Bot's chats with other people: what needs a look, where it answers, what they ask. */
export function useChats(agentId: string | null | undefined) {
  return useQuery({
    queryKey: [...qk.chats(agentId ?? ""), "overview"],
    enabled: !!agentId,
    queryFn: async () => must(await api.GET("/api/agents/{agentId}/chats", { params: { path: { agentId: agentId! } } })),
  });
}

/** Everyone who asked this Bot something, the latest first, narrowed by words or by a topic of today. */
export function useChatPeople(agentId: string, { q, topic }: { q?: string; topic?: string }, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: [...qk.chats(agentId), "people", q ?? "", topic ?? ""],
    enabled,
    initialPageParam: "",
    placeholderData: keepPreviousData,
    queryFn: async ({ pageParam }) =>
      must(
        await api.GET("/api/agents/{agentId}/chats/people", {
          params: {
            path: { agentId },
            query: { limit: 30, ...(q ? { q } : {}), ...(topic ? { topic } : {}), ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor || undefined,
  });
}

function useChatChange<Vars, Out>(run: (vars: Vars) => Promise<Out>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: run, onSuccess: () => void qc.invalidateQueries({ queryKey: ["chats"] }) });
}

/** The answer was fine after all. */
export function useClearMissed() {
  return useChatChange(async (missedId: string) =>
    done(await api.DELETE("/api/missed-answers/{missedId}", { params: { path: { missedId } } })),
  );
}

/** Say something in a chat as it is, without the Bot. */
export function usePostToChat() {
  return useChatChange(async ({ sessionId, text }: { sessionId: string; text: string }) =>
    done(await api.POST("/api/sessions/{sessionId}/posts", { params: { path: { sessionId } }, body: { text } })),
  );
}

/** What the right answer is: the Bot remembers it and can send a correction. */
export function useCorrectAnswer() {
  return useChatChange(
    async ({ sessionId, ...body }: { sessionId: string; right: string; question?: string; wrong?: string; send?: boolean }) =>
      must(await api.POST("/api/sessions/{sessionId}/corrections", { params: { path: { sessionId } }, body })),
  );
}
