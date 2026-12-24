import type { Task } from "../api/types";
import { useAgents } from "../api/queries";
import { go, path } from "../frame/route";
import { IconButton } from "../ui/controls";
import { ActorMark, BotMark } from "../ui/marks";
import { shortWhen } from "../ui/when";
import type { LineOf } from "./progress";
import { TaskMark } from "./TaskMark";
import { useTaskMenu } from "./useTaskMenu";

/** Who works on a task: its Bot, then every engine and Bot it handed work to. */
function TaskFaces({ task }: { task: Task }) {
  const bots = useAgents().data?.items;
  const others = [...new Map(task.workers.map((w) => [w.actor.id, w.actor])).values()].filter((a) => a.id !== task.bot_id);
  return (
    <span className="who">
      <BotMark bot={bots?.find((b) => b.id === task.bot_id)} />
      {others.slice(0, 3).map((a) => (
        <ActorMark key={a.id} actor={a} />
      ))}
    </span>
  );
}

/** A task in a wide list. */
export function TaskLine({ task, line, inProject }: { task: Task; line: LineOf; inProject?: boolean }) {
  const menu = useTaskMenu();
  return (
    <div
      className="crow"
      data-row={task.id}
      onContextMenu={(e) => {
        e.preventDefault();
        menu(task, { x: e.clientX, y: e.clientY });
      }}
    >
      <button type="button" className="line tr" onClick={() => go(path("t", task.id))}>
        <TaskMark task={task} />
        <span className="x">
          <span className="el">{task.title}</span>
          <small className="el">{line(task)}</small>
        </span>
        {task.project_id && !inProject ? <span className="mut pj">{task.project_id}</span> : null}
        <TaskFaces task={task} />
        <span className="mut d">{shortWhen(task.started_at)}</span>
      </button>
      <IconButton small icon="more" label={`「${task.title}」的更多操作`} aria-haspopup="menu" onClick={(e) => menu(task, e.currentTarget)} />
    </div>
  );
}
