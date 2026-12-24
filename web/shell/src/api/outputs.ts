import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";
import type { OutputComment, Shape } from "./types";

export function useOutputs(sessionId: string | null | undefined) {
  return useQuery({
    queryKey: qk.outputs(sessionId ?? ""),
    enabled: !!sessionId,
    queryFn: async () =>
      must(await api.GET("/api/sessions/{sessionId}/outputs", { params: { path: { sessionId: sessionId! } } })),
  });
}

/** One output with its versions. Their addresses are signed for a while only, hence the refetch. */
export function useOutput(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.output(id ?? ""),
    enabled: !!id,
    refetchInterval: 20 * 60_000,
    queryFn: async () => must(await api.GET("/api/outputs/{outputId}", { params: { path: { outputId: id! } } })),
  });
}

/** A text version's words, from its signed address. */
export function useOutputText(id: string, version: number, url: string | undefined) {
  return useQuery({
    queryKey: ["outputText", id, version],
    enabled: !!url,
    staleTime: Infinity,
    queryFn: async () => {
      const r = await fetch(url!, { credentials: "omit" });
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    },
  });
}

/** The names of a shape's pictures as addresses. */
function withAddresses(shape: Shape, filesUrl: string): Shape {
  if (shape.type !== "pages") return shape;
  const address = <T extends { image?: string }>(at: T): T =>
    at.image ? { ...at, image: filesUrl + at.image.split("/").map(encodeURIComponent).join("/") } : at;
  return { ...shape, pages: shape.pages.map((page) => ({ ...address(page), spots: page.spots.map(address) })) };
}

/** What a plugin's opener made of a file. */
export function useOpenedOutput(id: string, version: number, enabled: boolean) {
  return useQuery({
    queryKey: ["openedOutput", id, version],
    enabled,
    // What it shows never changes; the addresses of its pictures expire.
    staleTime: 30 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
    queryFn: async () => {
      const opened = must(
        await api.GET("/api/outputs/{outputId}/opened", { params: { path: { outputId: id }, query: { version } } }),
      );
      return withAddresses(opened.shape as unknown as Shape, opened.files_url);
    },
  });
}

function useOutputChange<Vars extends { id: string }, Out>(run: (vars: Vars) => Promise<Out>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (_out, { id }) => {
      void qc.invalidateQueries({ queryKey: qk.output(id) });
      void qc.invalidateQueries({ queryKey: ["outputs"] });
    },
  });
}

/** Save corrected words, or go back to an older version: both make a new one. */
export function useSaveOutput() {
  return useOutputChange(async ({ id, ...body }: { id: string; text?: string; base?: number; restore?: number }) =>
    must(await api.POST("/api/outputs/{outputId}/versions", { params: { path: { outputId: id } }, body })),
  );
}

export function useCommentOutput() {
  return useOutputChange(async ({ id, ...body }: { id: string; version?: number; comments: OutputComment[] }) =>
    must(await api.POST("/api/outputs/{outputId}/comments", { params: { path: { outputId: id } }, body })),
  );
}

export function useRenameOutput() {
  return useOutputChange(async ({ id, title }: { id: string; title: string }) =>
    must(await api.PATCH("/api/outputs/{outputId}", { params: { path: { outputId: id } }, body: { title } })),
  );
}

export function useDeleteOutput() {
  return useOutputChange(async ({ id }: { id: string }) =>
    done(await api.DELETE("/api/outputs/{outputId}", { params: { path: { outputId: id } } })),
  );
}
