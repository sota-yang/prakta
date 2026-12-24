import { useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { qk } from "../api/liveCache";
import { useSendSetup, type Subject } from "../api/setup";
import type { Session, Setup } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { pageOfSubject } from "./setupHome";

/** Opens the main Bot beside a thing and has it set the thing up, unless it is at that already. */
export function useStartSetup(): (subject: Subject) => Promise<void> {
  const shell = useShell();
  const qc = useQueryClient();
  const send = useSendSetup().mutateAsync;
  return useCallback(
    async (subject) => {
      go(pageOfSubject(subject));
      shell.pane.set(true);
      const at = qc.getQueryData<Setup>(qk.setup(subject.kind, subject.id))?.session_id;
      if (at && qc.getQueryData<Session>(qk.session(at))?.status === "running") return;
      try {
        await send(subject);
      } catch (error) {
        shell.failed(error, "发送失败，请重试");
      }
    },
    [qc, send, shell],
  );
}
