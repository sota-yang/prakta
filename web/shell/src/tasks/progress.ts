import { useMemo } from "react";
import { useOpenAsks, useOverview } from "../api/queries";
import { cjkSpace, plainSummary, type Ask, type Task } from "../api/types";
import { nowText } from "../conversation/workSteps";

/** A question's first line without Markdown marks, for one-line places. */
export function questionLine(question: string): string {
  const line = question.split("\n").find((l) => l.trim()) ?? "";
  return line
    .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "")
    .replace(/(\*\*|__|`)(.+?)\1/g, "$2")
    .trim();
}

export type LineOf = (task: Task) => string;

/** What stands under a task's title: the question it waits on, what is going on in it, or how it ended. */
export function useTaskLine(): LineOf {
  const asks = useOpenAsks().data?.items;
  const running = useOverview().data?.running;
  return useMemo(
    () => (task) => {
      if (task.state === "waiting") {
        const ask = asks?.find((a) => a.thing_id === task.id);
        return ask ? questionLine(ask.question) : "等你定";
      }
      if (task.state === "running") {
        const rows = running?.filter((r) => r.thing_id === task.id) ?? [];
        const worker = rows.find((r) => r.session.kind === "worker" && r.session.status === "running")?.session;
        if (worker) return cjkSpace(`${worker.actor.name} 在做「${worker.title}」`);
        const now = rows.find((r) => r.session.id === task.id)?.session.now;
        return nowText(now) || "正在做";
      }
      return plainSummary(task.result, 90) || "做完了";
    },
    [asks, running],
  );
}

/** Pinned first, then what waits for the owner, what is new, what is running. */
export function byUrgency(a: Task, b: Task): number {
  const rank = (t: Task) => (t.pinned ? 0 : t.state === "waiting" ? 1 : t.state === "running" ? 3 : t.seen ? 4 : 2);
  return rank(a) - rank(b) || b.updated_at.localeCompare(a.updated_at);
}

/** Open questions outside tasks, by the Bot that asks. */
export function asksInChats(asks: readonly Ask[] | undefined, tasks: readonly Task[] | undefined): Map<string, Ask[]> {
  const inTasks = new Set(tasks?.map((t) => t.id));
  const out = new Map<string, Ask[]>();
  for (const ask of asks ?? []) {
    if (ask.thing_id && inTasks.has(ask.thing_id)) continue;
    const bot = ask.chain?.find((a) => a.kind === "agent")?.id;
    if (bot) out.set(bot, [...(out.get(bot) ?? []), ask]);
  }
  return out;
}
