import { useCallback, useEffect, useRef, useState } from "react";
import { useSessions } from "../api/queries";
import type { Session } from "../api/types";
import { readStoredFlag, useStoredFlag } from "../hooks/useStoredFlag";
import { workspaceKey, type ViewKey } from "./router";

const NOTIFY_KEY = "prakta-notify";

function supported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

/** What a session's change tells the owner, or null when it is not worth a notification. */
export function notice(s: Session, was: string | undefined): string | null {
  if (s.own_terminal || s.status === was) return null;
  if (s.status === "waiting") return `${s.actor.name} 需要你处理`;
  const ran = was === "running" || was === "waiting";
  if (s.kind !== "worker" || !ran) return null;
  if (s.status === "done") return `${s.actor.name} 已完成`;
  if (s.status === "failed") return `${s.actor.name} 运行失败`;
  return null;
}

function target(s: Session): [ViewKey, URLSearchParams | undefined] {
  if (s.kind === "worker" && s.project_id && s.branch && !s.workspace_gone) {
    return [workspaceKey(s.project_id, s.branch), new URLSearchParams({ session: s.id })];
  }
  return [`s:${s.id}`, undefined];
}

/**
 * Browser notifications while the page is hidden: a session that starts
 * waiting on the owner, or a worker run that ends. Clicking one focuses the
 * tab and opens the session.
 */
export function useNotifications(go: (key: ViewKey, params?: URLSearchParams) => void) {
  const { data } = useSessions();
  const seen = useRef<Map<string, string> | null>(null);
  const goRef = useRef(go);

  useEffect(() => {
    goRef.current = go;
  });

  useEffect(() => {
    if (!data) return;
    const before = seen.current;
    seen.current = new Map(data.items.map((s) => [s.id, s.status]));
    if (!before || document.visibilityState === "visible") return;
    if (!supported() || Notification.permission !== "granted" || !readStoredFlag(NOTIFY_KEY, true)) return;
    for (const s of data.items) {
      const body = notice(s, before.get(s.id));
      if (!body) continue;
      try {
        // The tag folds the same event from several open tabs into one.
        const n = new Notification(s.title, { body, tag: `${s.id}:${s.status}` });
        n.onclick = () => {
          window.focus();
          goRef.current(...target(s));
          n.close();
        };
      } catch {
        // Some mobile browsers only notify through a service worker.
        return;
      }
    }
  }, [data]);
}

/** The 设置 → 通用 switch: the per-browser choice and the browser's permission. */
export function useBrowserNotify() {
  const [pref, setPref] = useStoredFlag(NOTIFY_KEY, true);
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(() =>
    supported() ? Notification.permission : "unsupported",
  );
  const setOn = useCallback(
    (on: boolean) => {
      setPref(on);
      // The switch is the user gesture browsers require for the prompt.
      if (on && supported() && Notification.permission === "default") {
        void Notification.requestPermission().then(setPermission);
      }
    },
    [setPref],
  );
  return { on: pref && permission === "granted", permission, setOn };
}
