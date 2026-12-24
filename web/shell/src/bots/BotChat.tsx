import { useTaskList } from "../api/tasks";
import type { Agent, Task } from "../api/types";
import { Conversation } from "../conversation/Conversation";
import { PaneHead } from "../frame/Page";
import { TaskRow } from "../frame/LeftColumn";
import { go, path } from "../frame/route";
import { BotModel } from "../models/SessionModel";
import { useOutputBeside } from "../outputs/useOutputBeside";
import { byUrgency, useTaskLine } from "../tasks/progress";
import { useTaskMenu } from "../tasks/useTaskMenu";
import { Button } from "../ui/controls";
import { BotFrame } from "./BotFrame";

const DONE_SHOWN = 6;

/** The one long conversation with a Bot; what it was asked to do stands beside it. */
export function BotChat({ bot }: { bot: Agent }) {
  const tasks = useTaskList({ bot: bot.id, limit: 40 }).data?.pages[0]?.items;
  const beside = useOutputBeside();
  const sessionId = bot.dm_session_id ?? `dm-${bot.id}`;
  return (
    <BotFrame
      bot={bot}
      tab="chat"
      scroll={false}
      pane={beside.pane ?? (tasks?.length ? { id: "tasks", body: <TasksOf botId={bot.id} tasks={tasks} /> } : null)}
    >
      <Conversation
        sessionId={sessionId}
        open={{ output: beside.show, worker: (id) => go(path("c", id)) }}
        label={`跟${/^\w/.test(bot.name) ? " " : ""}${bot.name}${/\w$/.test(bot.name) ? " " : ""}说`}
        model={<BotModel bot={bot} />}
        empty={<p className="none">还没聊过。随便问；要它办事的话，会自动开一个任务。</p>}
      />
    </BotFrame>
  );
}

function TasksOf({ botId, tasks }: { botId: string; tasks: Task[] }) {
  const line = useTaskLine();
  const menu = useTaskMenu();
  const open = tasks.filter((t) => t.state !== "done" || !t.seen).sort(byUrgency);
  const done = tasks.filter((t) => t.state === "done" && t.seen);
  const rows = (list: Task[]) => (
    <div className="tl">
      {list.map((t) => (
        <TaskRow
          key={t.id}
          task={t}
          line={line(t)}
          onContextMenu={(e) => {
            e.preventDefault();
            menu(t, { x: e.clientX, y: e.clientY });
          }}
        />
      ))}
    </div>
  );
  return (
    <>
      <PaneHead title="它的任务" />
      <div className="pb">
        {open.length ? (
          <>
            <h3>进行中</h3>
            {rows(open)}
          </>
        ) : null}
        {done.length ? (
          <>
            <h3>最近做完的</h3>
            {rows(done.slice(0, DONE_SHOWN))}
          </>
        ) : null}
        <Button kind="quiet" onClick={() => go(`tasks/done?${new URLSearchParams({ bot: botId })}`)}>
          看全部
        </Button>
      </div>
    </>
  );
}
