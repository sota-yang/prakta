import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, must } from "./client";
import { qk } from "./liveCache";
import type { components } from "./schema.gen";
import type { Effort, ModelsConfig } from "./types";

export type GeneralUpdate = components["schemas"]["GeneralSettingsUpdate"];

export function useSaveGeneral() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: GeneralUpdate) => must(await api.PUT("/api/settings/general", { body })),
    onSuccess: (now) => qc.setQueryData(qk.generalSettings, now),
  });
}

function useModelsChange<Vars>(run: (vars: Vars) => Promise<ModelsConfig>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: run, onSuccess: (now) => qc.setQueryData(qk.models, now) });
}

/** What every Bot uses that has nothing of its own. */
export function useSetDefaultModel() {
  return useModelsChange(async (body: { model?: string; effort?: Effort }) => must(await api.PUT("/api/models/default", { body })));
}

export function useSetUsualModel() {
  return useModelsChange(async (body: { model: string; usual: boolean }) => must(await api.PUT("/api/models/usual", { body })));
}

export function useSetContextWindow() {
  return useModelsChange(async (body: { model: string; tokens: number | null }) => must(await api.PUT("/api/models/context-window", { body })));
}

export function useRefreshModels() {
  return useModelsChange<void>(async () => must(await api.POST("/api/models/refresh")));
}
