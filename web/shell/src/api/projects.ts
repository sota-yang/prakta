import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";

/** Forgets a project. The owner's own checkout stays; worktrees Prakta made go. */
export function useRemoveProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (projectId: string) =>
      done(await api.DELETE("/api/projects/{projectId}", { params: { path: { projectId } } })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.projects });
      void qc.invalidateQueries({ queryKey: qk.tree });
    },
  });
}

/** What Bots and Workers are told about a project; Bots add to it too. */
export function useProjectNotes(projectId: string) {
  return useQuery({
    queryKey: ["projectNotes", projectId],
    queryFn: async () =>
      must(await api.GET("/api/projects/{projectId}/notes", { params: { path: { projectId } } })).text,
  });
}

export function useSaveProjectNotes(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (text: string) =>
      must(await api.PUT("/api/projects/{projectId}/notes", { params: { path: { projectId } }, body: { text } })).text,
    onSuccess: (text) => qc.setQueryData(["projectNotes", projectId], text),
  });
}
