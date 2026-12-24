import type { Task, TaskWorker } from "../api/types";
import { nowText } from "../conversation/workSteps";
import { cx } from "../ui/controls";
import { ActorMark } from "../ui/marks";
import { useSlowRunning } from "./progress";
import { WorkerMark, workerStep } from "./TaskMark";

/** `3 个 Worker，已完成 1 个` */
export function workersLine(workers: readonly TaskWorker[]): string {
  const done = workers.filter((w) => w.status === "done").length;
  if (!workers.length) return "";
  return `${workers.length} 个 Worker，${done === workers.length ? "全部完成" : `已完成 ${done} 个`}`;
}

/** What a task was split into, one row for each piece. */
export function WorkerRows({ task, current, onOpen }: { task: Task; current?: string; onOpen: (worker: TaskWorker) => void }) {
  const running = useSlowRunning();
  return task.workers.map((w) => {
    const step = workerStep(w.status);
    const now = nowText(running?.find((r) => r.session.id === w.id)?.session.now);
    return (
      <button
        key={w.id}
        type="button"
        className={cx("wk", step)}
        data-row={w.id}
        aria-current={w.id === current || undefined}
        onClick={() => onOpen(w)}
      >
        <ActorMark actor={w.actor} />
        <span className="x">
          <span className="el">{w.title}</span>
          <small className="el">
            {w.actor.name}
            {step === "waiting" ? "，待确认" : step === "failed" ? "，失败" : now ? `，${now}` : ""}
          </small>
        </span>
        <WorkerMark status={w.status} />
      </button>
    );
  });
}
