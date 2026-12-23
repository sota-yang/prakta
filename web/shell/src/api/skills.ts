import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, done, must } from "./client";
import { qk } from "./liveCache";

function useSkillsChange<Vars, Out>(run: (vars: Vars) => Promise<Out>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => {
      for (const queryKey of [qk.skills, ["skill"], ["skillFile"]]) void qc.invalidateQueries({ queryKey });
    },
  });
}

export function useCreateSkill() {
  return useSkillsChange(async (body: { title: string; description: string; text?: string }) => must(await api.POST("/api/skills", { body })));
}

export function useDeleteSkill() {
  return useSkillsChange(async (skillId: string) => done(await api.DELETE("/api/skills/{skillId}", { params: { path: { skillId } } })));
}

export function useSaveSkill() {
  return useSkillsChange(async ({ skillId, path, content }: { skillId: string; path: string; content: string }) =>
    must(await api.PUT("/api/skills/{skillId}/files/{path}", { params: { path: { skillId, path } }, body: { content } })),
  );
}

/** Give one skill to a Bot or take it away, from its next message on. */
export function useSetBotSkill() {
  return useSkillsChange(async ({ agentId, skillId, on }: { agentId: string; skillId: string; on: boolean }) =>
    must(await api.PATCH("/api/agents/{agentId}/skills/{skillId}", { params: { path: { agentId, skillId } }, body: { on } })),
  );
}
