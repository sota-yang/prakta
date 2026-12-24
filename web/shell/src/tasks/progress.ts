import { useMemo } from "react";
import { useOpenAsks, useOverview } from "../api/queries";
import { cjkSpace, plainSummary, type Ask, type Task } from "../api/types";
import { nowText } from "../conversation/workSteps";
import { useAtMostEvery } from "../hooks/useAtMostEvery";

/** A question's first line without Markdown marks, for one-line places. */
export function questionLine(question: string): string {
  const line = question.split("\n").find((l) => l.trim()) ?? "";
  return line
    .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "")
    .replace(/(\*\*|__|`)(.+?)\1/g, "$2")
    .trim();
}

/** Whether a question is too long to be set like a heading. */
export const isLong = (question: string) => questionLine(question).length > 48;

/** How long a line about running work stands before the next one replaces it. */
const LINE_MS = 4000;

/** What runs now, for lists: it changes slowly enough to be read. */
export function useSlowRunning() {
  return useAtMostEvery(useOverview().data?.running, LINE_MS);
}

export type LineOf = (task: Task) => string;

/** What stands under a task's title: the question it waits on, what is going on in it, or how it ended. */
export function useTaskLine(): LineOf {
  const asks = useOpenAsks().data?.items;
  const running = useSlowRunning();
  return useMemo(
    () => (task) => {
      if (task.state === "waiting") {
        const ask = asks?.find((a) => a.thing_id === task.id);
        return ask ? questionLine(ask.question) : "待确认";
      }
      if (task.state === "running") {
        const rows = running?.filter((r) => r.thing_id === task.id) ?? [];
        const worker = rows.find((r) => r.session.kind === "worker" && r.session.status === "running")?.session;
        if (worker) return cjkSpace(`${worker.actor.name}：${worker.title}`);
        const now = rows.find((r) => r.session.id === task.id)?.session.now;
        return nowText(now) || "运行中";
      }
      return plainSummary(task.result, 90) || "已完成";
    },
    [asks, running],
  );
}

/** Pinned first, then what waits for the owner, then by when it was last set to work: finishing or looking moves nothing. */
export function byStart(a: Task, b: Task): number {
  const rank = (t: Task) => (t.pinned ? 0 : t.state === "waiting" ? 1 : 2);
  return rank(a) - rank(b) || b.started_at.localeCompare(a.started_at);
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
