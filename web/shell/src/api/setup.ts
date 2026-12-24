import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { stepsOf } from "../conversation/timelineModel";
import { api, must } from "./client";
import { qk, setUpFurther, upsertEntry } from "./liveCache";
import { useSession, useSessionEntries } from "./queries";
import type { SessionEntry, Setup, SetupKind } from "./types";

/** What the main Bot sets up: one Bot, plugin or skill. */
export interface Subject {
  kind: SetupKind;
  id: string;
}

const inPath = ({ kind, id }: Subject) => ({ params: { path: { kind, subjectId: id } } });

export function useSetup({ kind, id }: Subject) {
  return useQuery({
    queryKey: qk.setup(kind, id),
    queryFn: async () => must(await api.GET("/api/setup/{kind}/{subjectId}", inPath({ kind, id }))),
  });
}

let sent = 0;

/** Shows what was said at once; the entry the server records takes its place (`upsertEntry`). */
function showSent(qc: QueryClient, sessionId: string, text: string) {
  qc.setQueryData<SessionEntry[]>(qk.entries(sessionId), (list) => {
    if (!list?.length) return list;
    const entry: SessionEntry = {
      id: `${sessionId}#sent-${++sent}`,
      seq: list.at(-1)!.seq + 1,
      at: new Date().toISOString(),
      session_id: sessionId,
      kind: "message",
      speaker: { kind: "owner", id: "owner", name: "" },
      text,
    };
    return upsertEntry(list, entry);
  });
}

/** Tells the main Bot what to set up; without `text` it starts with what is missing. */
export function useSendSetup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ text, ...subject }: Subject & { text?: string }) =>
      must(await api.POST("/api/setup/{kind}/{subjectId}/messages", { ...inPath(subject), body: text ? { text } : {} })),
    onMutate: ({ kind, id }) => qc.getQueryData<Setup>(qk.setup(kind, id))?.session_id,
    onSuccess: (setup, { kind, id, text }, before) => {
      if (before && text) showSent(qc, before, text);
      qc.setQueryData(qk.setup(kind, id), setup);
    },
  });
}

export function useUndoSetupChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (changeId: string) => must(await api.POST("/api/setup/changes/{changeId}/undo", { params: { path: { changeId } } })),
    onSuccess: (change) => {
      qc.setQueriesData<Setup>({ queryKey: ["setup"] }, (d) => d && { ...d, changes: d.changes.map((c) => (c.id === change.id ? change : c)) });
      setUpFurther(qc);
    },
  });
}

/** Reads again what is on the page each time the main Bot got a step further; its changes are told only at the end of a turn. */
export function useFollowSetup(sessionId: string | null | undefined) {
  const qc = useQueryClient();
  const status = useSession(sessionId).data?.status;
  const steps = useSessionEntries(sessionId).data?.flatMap(stepsOf).filter((s) => s.status === "completed").length;
  const now = status && steps !== undefined ? `${status}:${steps}` : undefined;
  const last = useRef(now);
  useEffect(() => {
    if (last.current !== undefined && last.current !== now) setUpFurther(qc);
    last.current = now;
  }, [now, qc]);
}
