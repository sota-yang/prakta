import { useCallback, useMemo } from "react";
import { useAgents, useMachines, useSessions, useWorkers } from "../api/queries";
import type { ActorRef, Agent, Session } from "../api/types";
import type { HandoffTarget } from "../components/Timeline";

/** Session by id from the sessions index (kept fresh by live upserts). */
export function useSessionLookup() {
  const { data } = useSessions();
  const map = useMemo(() => new Map((data?.items ?? []).map((s) => [s.id, s])), [data]);
  return useCallback((id: string | null | undefined) => (id ? map.get(id) : undefined), [map]);
}

export function handoffTarget(s: Session | undefined): HandoffTarget | undefined {
  if (!s) return undefined;
  const worker = s.kind === "worker" || s.actor.kind === "worker";
  return {
    // A web conversation (an agent's own chat) shows no place on the chip.
    where: !worker && s.place.kind === "web" ? "" : s.title,
    actor: s.actor,
    state: s.status,
    worker,
    add: worker ? (s.changes?.added ?? undefined) : undefined,
    del: worker ? (s.changes?.removed ?? undefined) : undefined,
  };
}

export function useWorkerActor() {
  const { data } = useWorkers();
  return useCallback(
    (id: string | null | undefined): ActorRef | undefined => {
      if (!id) return undefined;
      const w = data?.items.find((x) => x.id === id);
      return w ? { kind: "worker", id: w.id, name: w.name, icon: w.icon ?? w.id } : undefined;
    },
    [data],
  );
}

export function useAgentLookup() {
  const { data } = useAgents();
  return useCallback((id: string | null | undefined): Agent | undefined => data?.items.find((a) => a.id === id), [data]);
}

/**
 * The branch that changes merge into, as the shell names it. Simple mode knows
 * the project's default branch only as 主分支; another base is always named.
 * Follows Chinese text directly: a branch name brings its own space.
 */
export function baseLabel(base: string, project: { default_branch?: string | null } | undefined, pro: boolean): string {
  return !base || (!pro && base === project?.default_branch) ? "主分支" : ` ${base}`;
}

export function agentRef(a: Agent): ActorRef {
  return { kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon };
}

/** Main machine id and a name lookup. */
export function useMachinesInfo() {
  const { data } = useMachines();
  return useMemo(() => {
    const items = data?.items ?? [];
    const main = items.find((m) => m.is_main)?.id;
    return {
      mainId: main,
      name: (id: string | null | undefined) => items.find((m) => m.id === id)?.name ?? id ?? undefined,
      machine: (id: string | null | undefined) => {
        const m = items.find((x) => x.id === id) ?? items.find((x) => x.is_main);
        return m ? { name: m.name, isMain: !!m.is_main } : undefined;
      },
    };
  }, [data]);
}
