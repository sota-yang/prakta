import type { Task } from "../api/types";
import { Icon } from "../icons";
import { ActorMark } from "../ui/marks";
import { workerStep } from "./TaskMark";
import { workersLine } from "./WorkerRows";

/** Where the work was split: who has it and how far they are. */
export function TeamCard({ task, onOpen }: { task: Task; onOpen: () => void }) {
  const actors = [...new Map(task.workers.map((w) => [w.actor.id, w.actor])).values()];
  return (
    <button type="button" className="teamb" onClick={onOpen}>
      <span className="stackf">
        {actors.slice(0, 4).map((a) => (
          <ActorMark key={a.id} actor={a} size="l" />
        ))}
      </span>
      <span className="x">
        <b>分给 {workersLine(task.workers)}</b>
        <span className="prog">
          {task.workers.map((w) => (
            <i key={w.id} className={workerStep(w.status)} />
          ))}
        </span>
      </span>
      <Icon name="chev" />
    </button>
  );
}
