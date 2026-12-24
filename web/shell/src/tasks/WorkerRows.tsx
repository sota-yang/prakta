import type { TaskWorker } from "../api/types";
import { cx } from "../ui/controls";
import { ActorMark } from "../ui/marks";
import { STEP_TEXT, WorkerMark, workerStep } from "./TaskMark";

/** `3 个 Worker，已完成 1 个` */
export function workersLine(workers: readonly TaskWorker[]): string {
  const done = workers.filter((w) => w.status === "done").length;
  if (!workers.length) return "";
  return `${workers.length} 个 Worker，${done === workers.length ? "全部完成" : `已完成 ${done} 个`}`;
}

/** What a task was split into, one row for each piece. What a Worker does right now stands in its own conversation. */
export function WorkerRows({ workers, onOpen }: { workers: readonly TaskWorker[]; onOpen: (worker: TaskWorker) => void }) {
  return workers.map((w) => {
    const step = workerStep(w.status);
    return (
      <button key={w.id} type="button" className={cx("wk", step)} data-row={w.id} onClick={() => onOpen(w)}>
        <ActorMark actor={w.actor} />
        <span className="x">
          <span className="el">{w.title}</span>
          <small className="el">
            {w.actor.name}，{STEP_TEXT[step]}
          </small>
        </span>
        <WorkerMark status={w.status} />
      </button>
    );
  });
}
