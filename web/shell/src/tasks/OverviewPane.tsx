import { useSessionMemories } from "../api/memories";
import type { Output, OutputBrief, Task, ViewDescriptor } from "../api/types";
import { PaneHead } from "../frame/Page";
import { Icon } from "../icons";
import { OutputCard } from "../outputs/OutputCard";
import { Widget } from "../plugins/Widget";
import { LongText } from "../ui/LongText";
import { useTaskLine } from "./progress";
import { WorkerRows, workersLine } from "./WorkerRows";

/** How a task is going: what is wanted, what came of it, who works on it. */
export function OverviewPane({
  task,
  outputs,
  views,
  onOpen,
}: {
  task: Task;
  /** With the code changes, which a task's own list leaves out; undefined while they load. */
  outputs: Array<OutputBrief & Pick<Output, "changes">> | undefined;
  views: ViewDescriptor[];
  /** `o:<output>`, `w:<worker>` or `mem:<bot>/<file>`. */
  onOpen: (what: string) => void;
}) {
  const line = useTaskLine();
  const used = useSessionMemories(task.id).data?.items ?? [];
  const result = task.state === "done" ? task.result : undefined;
  const made: Array<OutputBrief & Partial<Pick<Output, "changes">>> = outputs ?? task.outputs;
  return (
    <>
      <PaneHead title="概览" />
      <div className="pb">
        {task.goal ? (
          <dl className="goal">
            <dt>目标</dt>
            <dd>
              <LongText text={task.goal} chars={140} />
            </dd>
            {result ? null : (
              <>
                <dt>进展</dt>
                <dd>{line(task)}</dd>
              </>
            )}
          </dl>
        ) : null}
        {result ? (
          <>
            <h3>结果</h3>
            <div className="res" role="region" aria-label="结果">
              <LongText text={result} markdown chars={500} lines={20} />
            </div>
          </>
        ) : null}
        {made.length ? (
          <>
            <h3>产物</h3>
            <div className="outs">
              {made.map((o) => (
                <OutputCard key={o.id} output={o} changes={o.changes} onOpen={() => onOpen(`o:${o.id}`)} />
              ))}
            </div>
          </>
        ) : null}
        {task.workers.length ? (
          <>
            <h3>{workersLine(task.workers)}</h3>
            <div className="tl">
              <WorkerRows workers={task.workers} onOpen={(w) => onOpen(`w:${w.id}`)} />
            </div>
          </>
        ) : null}
        {views.map((v) => (
          <Widget key={v.id} view={v} place="side" sessionId={task.id} />
        ))}
        {used.length ? (
          <>
            <h3>引用的记忆</h3>
            <div className="card">
              {used.map((m) => (
                <button key={`${m.agent_id}/${m.file}`} type="button" className="line memu" onClick={() => onOpen(`mem:${m.agent_id}/${m.file}`)}>
                  <Icon name="mem" />
                  <span className="x el">{m.title}</span>
                  <Icon name="chev" />
                </button>
              ))}
            </div>
          </>
        ) : null}
      </div>
    </>
  );
}
