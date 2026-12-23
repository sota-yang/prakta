import type { Task, TaskWorker } from "../api/types";
import { Icon } from "../icons";

/** Waiting for the owner, under way, new, or over. */
export function TaskMark({ task }: { task: Pick<Task, "state" | "seen"> }) {
  if (task.state === "waiting") return <span className="dot wait" title="等你定" />;
  if (task.state === "running") return <span className="spin" title="正在做" />;
  if (!task.seen) return <span className="dot new" title="做完了，你还没看" />;
  return (
    <span className="okt">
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

export function WorkerMark({ status }: { status: TaskWorker["status"] }) {
  const step = workerStep(status);
  return (
    <span className={`stt ${step}`}>
      {step === "done" ? (
        <Icon name="tick" />
      ) : step === "running" ? (
        <span className="spin" />
      ) : (
        <span className={`dot ${step === "waiting" ? "wait" : step === "failed" ? "err" : "idle"}`} />
      )}
    </span>
  );
}
