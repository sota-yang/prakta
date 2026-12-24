import type { Task, TaskWorker } from "../api/types";
import { Icon } from "../icons";

/** Waiting for the owner, running, finished and not looked at, or over. */
export function TaskMark({ task }: { task: Pick<Task, "state" | "seen"> }) {
  if (task.state === "waiting") return <span className="dot wait" title="待确认" />;
  if (task.state === "running") return <span className="run" title="运行中" />;
  if (!task.seen) return <span className="dot new" title="未读" />;
  return (
    <span className="okt" title="已完成">
      <Icon name="tick" />
    </span>
  );
}

type WorkerStep = "waiting" | "running" | "done" | "failed" | "idle";

export function workerStep(status: TaskWorker["status"]): WorkerStep {
  switch (status) {
    case "waiting":
    case "running":
    case "failed":
    case "done":
      return status;
    default:
      return "idle";
  }
}

export const STEP_TEXT: Record<WorkerStep, string> = { waiting: "待确认", running: "运行中", done: "已完成", failed: "失败", idle: "已停止" };

export function WorkerMark({ status }: { status: TaskWorker["status"] }) {
  const step = workerStep(status);
  return (
    <span className={`stt ${step}`}>
      {step === "done" ? (
        <Icon name="tick" />
      ) : step === "running" ? (
        <span className="run" />
      ) : (
        <span className={`dot ${step === "waiting" ? "wait" : step === "failed" ? "err" : "idle"}`} />
      )}
    </span>
  );
}
