import type { TaskWorker } from "../api/types";
import { Icon } from "../icons";
import { WorkerRows, workersLine } from "./WorkerRows";

const SHOWN = 6;

/** Where the work was split: each piece, who has it and how far it is. */
export function TeamCard({ workers, onOpen, onAll }: { workers: readonly TaskWorker[]; onOpen: (workerId: string) => void; onAll: () => void }) {
  return (
    <section className="teamb" aria-label="Worker">
      {workers.length > 1 ? (
        <button type="button" className="th" onClick={onAll}>
          <b>{workersLine(workers)}</b>
          <Icon name="chev" />
        </button>
      ) : null}
      <WorkerRows workers={workers.slice(0, SHOWN)} onOpen={(w) => onOpen(w.id)} />
      {workers.length > SHOWN ? (
        <button type="button" className="more" onClick={onAll}>
          查看其余 {workers.length - SHOWN} 个
        </button>
      ) : null}
    </section>
  );
}
