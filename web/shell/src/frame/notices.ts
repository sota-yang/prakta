import { useCallback, useEffect, useRef, useState } from "react";
import { useGeneralSettings, useOpenAsks } from "../api/queries";
import { useFollowedTasks } from "../api/tasks";
import type { Ask, Task } from "../api/types";
import { questionLine } from "../tasks/progress";
import { go, path } from "./route";

const KEY = "prakta-notify";
const supported = () => typeof window !== "undefined" && "Notification" in window;
const wanted = () => localStorage.getItem(KEY) !== "off";

interface Notice {
  /** The same notice from several open pages is shown once. */
  tag: string;
  title: string;
  body: string;
  to: string;
}

/** What is new for the owner since `before`: questions that came, tasks that ended. */
export function newNotices(
  before: { asks: ReadonlySet<string>; tasks: ReadonlyMap<string, Task["state"]> },
  asks: readonly Ask[],
  tasks: readonly Task[],
): Array<Notice & { urgent: boolean }> {
  const asked = asks
    .filter((a) => !before.asks.has(a.id))
    .map((a) => ({
      tag: a.id,
      title: a.title || "有事等你定",
      body: questionLine(a.question),
      to: a.thing_id && tasks.some((t) => t.id === a.thing_id) ? path("t", a.thing_id) : "focus",
      urgent: !!a.urgent,
    }));
  const ended = tasks
    .filter((t) => t.state === "done" && !t.seen && ["running", "waiting"].includes(before.tasks.get(t.id) ?? ""))
    .map((t) => ({ tag: `${t.id}:done`, title: t.title, body: "做完了", to: path("t", t.id), urgent: false }));
  return [...asked, ...ended];
}

/** Whether `at` (`HH:MM`) lies in hours that may pass midnight. */
export function isQuiet(hours: { on?: boolean; from?: string; to?: string } | undefined, at: string): boolean {
  if (!hours?.on || !hours.from || !hours.to || hours.from === hours.to) return false;
  return hours.from < hours.to ? hours.from <= at && at < hours.to : at >= hours.from || at < hours.to;
}

/** Tells the owner through the browser, and its tab, while they look at something else. */
export function useNotices() {
  const asks = useOpenAsks().data?.items;
  const waiting = asks?.length;
  useEffect(() => {
    document.title = waiting ? `(${waiting}) Prakta` : "Prakta";
  }, [waiting]);
  const tasks = useFollowedTasks().data?.items;
  const quiet = useGeneralSettings().data?.quiet_hours;
  const seen = useRef<{ asks: Set<string>; tasks: Map<string, Task["state"]> } | null>(null);
  useEffect(() => {
    if (!asks || !tasks) return;
    const before = seen.current;
    seen.current = { asks: new Set(asks.map((a) => a.id)), tasks: new Map(tasks.map((t) => [t.id, t.state])) };
    if (!before || document.visibilityState === "visible" || !supported()) return;
    if (Notification.permission !== "granted" || !wanted()) return;
    const now = new Date().toTimeString().slice(0, 5);
    for (const { tag, title, body, to, urgent } of newNotices(before, asks, tasks)) {
      if (!urgent && isQuiet(quiet, now)) continue;
      try {
        const shown = new Notification(title, { body, tag });
        shown.onclick = () => {
          window.focus();
          go(to);
          shown.close();
        };
      } catch {
        // Some phones only notify through a service worker.
        return;
      }
    }
  }, [asks, tasks, quiet]);
}

/** This browser's switch, and whether the browser lets it. */
export function useBrowserNotices() {
  const [on, setOn] = useState(wanted);
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(() => (supported() ? Notification.permission : "unsupported"));
  const set = useCallback((next: boolean) => {
    localStorage.setItem(KEY, next ? "on" : "off");
    setOn(next);
    // Browsers ask only after a click, and this is one.
    if (next && supported() && Notification.permission === "default") void Notification.requestPermission().then(setPermission);
  }, []);
  return { on: on && permission === "granted", permission, set };
}
