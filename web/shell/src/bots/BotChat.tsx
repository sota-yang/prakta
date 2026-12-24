import { useTaskList } from "../api/tasks";
import { cjkSpace, type Agent, type Task } from "../api/types";
import { Conversation } from "../conversation/Conversation";
import { addExample } from "../conversation/drafts";
import { PaneHead } from "../frame/Page";
import { TaskRow } from "../frame/LeftColumn";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { BotModel } from "../models/SessionModel";
import { useOutputBeside } from "../outputs/useOutputBeside";
import { byStart, useTaskLine } from "../tasks/progress";
import { useTaskMenu } from "../tasks/useTaskMenu";
import { Button } from "../ui/controls";
import { BotFrame } from "./BotFrame";

const SHOWN = 12;
const EXAMPLES = ["创建一个 Bot，每周五汇总项目进展", "连接飞书或 Telegram", "添加本机的代码项目"];

/** The one long conversation with a Bot; what it was asked to do stands beside it. */
export function BotChat({ bot }: { bot: Agent }) {
  const tasks = useTaskList({ bot: bot.id, limit: 30 }).data?.pages[0]?.items;
  const { drafts } = useShell();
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
        label={cjkSpace(`给${bot.name}发消息`)}
        model={<BotModel bot={bot} />}
        empty={
          bot.is_owner_assistant ? (
            <div className="tries v">
              {EXAMPLES.map((text) => (
                <button key={text} type="button" onClick={() => addExample(drafts, sessionId, text, EXAMPLES)}>
                  {text}
                </button>
              ))}
            </div>
          ) : (
            <p className="none">暂无对话</p>
          )
        }
      />
    </BotFrame>
  );
}

function TasksOf({ botId, tasks }: { botId: string; tasks: Task[] }) {
  const line = useTaskLine();
  const menu = useTaskMenu();
  return (
    <>
      <PaneHead title="任务" />
      <div className="pb">
        <div className="tl">
          {[...tasks]
            .sort(byStart)
            .slice(0, SHOWN)
            .map((t) => (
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
        <Button kind="quiet" onClick={() => go(`tasks?${new URLSearchParams({ bot: botId })}`)}>
          查看全部
        </Button>
      </div>
    </>
  );
}
