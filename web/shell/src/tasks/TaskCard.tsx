import { useTask } from "../api/tasks";
import { go, path } from "../frame/route";
import { Icon } from "../icons";
import { cx } from "../ui/controls";
import { useTaskLine } from "./progress";
import { TaskMark } from "./TaskMark";

/** A task opened from a conversation, where it was opened; it says how it goes. */
export function TaskCard({ taskId, title }: { taskId: string; title: string }) {
  const task = useTask(taskId).data;
  const line = useTaskLine();
  return (
    <button type="button" className="tcard" onClick={() => go(path("t", taskId))}>
      {task ? <TaskMark task={task} /> : <span className="dot idle" />}
      <span className="x">
        <small>这句开了一个任务</small>
        <b className="el">{task?.title ?? title}</b>
        {task ? <small className={cx("el", task.state === "running" && "shim")}>{line(task)}</small> : null}
      </span>
      <Icon name="chev" />
    </button>
  );
}
