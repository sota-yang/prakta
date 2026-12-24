import { useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { isSendingSetup, isSettingUp, useSendSetup, type Subject } from "../api/setup";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { pageOfSubject } from "./setupHome";

/** Opens the main Bot beside a thing, ready to be told what to do. */
export function useOpenSetup(): (subject: Subject) => void {
  const { pane } = useShell();
  return useCallback(
    (subject) => {
      go(pageOfSubject(subject));
      pane.set(true);
      requestAnimationFrame(() => document.querySelector<HTMLElement>("#panel .comp textarea")?.focus({ preventScroll: true }));
    },
    [pane],
  );
}

/** Has the main Bot set a thing up, unless it is at that already; `show` opens it beside the thing. */
export function useStartSetup(): (subject: Subject, show?: boolean) => Promise<void> {
  const { failed, pane } = useShell();
  const qc = useQueryClient();
  const send = useSendSetup().mutateAsync;
  return useCallback(
    async (subject, show = true) => {
      if (show) {
        go(pageOfSubject(subject));
        pane.set(true);
      }
      if (isSendingSetup(qc, subject) || isSettingUp(qc, subject)) return;
      try {
        await send(subject);
      } catch (error) {
        failed(error, "发送失败，请重试");
      }
    },
    [failed, pane, qc, send],
  );
}
