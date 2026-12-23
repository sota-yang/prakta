import { useStopSession } from "../api/queries";
import type { Session } from "../api/types";
import { useShell } from "./shellContext";

/** Whether the owner can stop it from here; a session in their own terminal is theirs to end there. */
export const canStop = (s: Session | undefined): s is Session =>
  !!s && (s.status === "running" || s.status === "waiting") && !s.own_terminal;

/** Stops a conversation's work, asking first when that drops a question it waits on. */
export function useStopRun(): (session: Session) => void {
  const shell = useShell();
  const stop = useStopSession();
  return (session) => {
    const drops = session.status === "waiting" && !!session.open_asks?.length;
    if (drops && !window.confirm("还有问题没回答。停止会关闭这些问题，并结束这次工作。确定吗？")) return;
    stop.mutate(session.id, {
      onSuccess: () => shell.toast("已停止"),
      onError: () => shell.toast("停止失败，请重试"),
    });
  };
}
