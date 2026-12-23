import { useAgents, useCreateSession, useSchedules } from "../api/queries";
import { Aic } from "../components/Avatar";
import { Composer } from "../components/Composer";
import { agentRef } from "../app/lookups";
import { useDraft } from "../app/drafts";
import { useShell } from "../app/shellContext";

/** What a conversation with the assistant is about; also the tab key. */
export type BotTask =
  | { kind: "newbot" }
  | { kind: "editbot"; agentId: string }
  | { kind: "newsched"; agentId: string }
  | { kind: "editsched"; scheduleId: string };

export function botTaskKey(task: BotTask): string {
  if (task.kind === "newbot") return "newbot";
  return `${task.kind}:${task.kind === "editsched" ? task.scheduleId : task.agentId}`;
}

/** The first-message prefixes the `prakta-bots` seed skill keys on. */
export function botTaskPrefix(
  task: BotTask,
  names: { agent?: { id: string; name: string }; schedule?: { id: string; title: string } },
): string {
  const { agent, schedule } = names;
  if (task.kind === "editbot" && agent) return `编辑 Bot「${agent.name}」（${agent.id}）：`;
  if (task.kind === "newsched" && agent) return `新建定时任务（Bot「${agent.name}」，${agent.id}）：`;
  if (task.kind === "editsched" && schedule) return `编辑定时任务「${schedule.title}」（${schedule.id}）：`;
  return "新建 Bot：";
}

const PLACEHOLDER: Record<BotTask["kind"], string> = {
  newbot: "比如：每天早上把飞书群里的未读消息整理成要点发给我",
  editbot: "比如：回复短一点；遇到退款问题先问我",
  newsched: "比如：每个工作日 9 点汇总昨天的群消息发给我",
  editsched: "比如：改到每周一 10 点；只发给我",
};

/**
 * 新建助手 / 编辑助手 / 新建定时任务 / 编辑定时任务: a new conversation with
 * the owner's assistant about one Bot or schedule. Editing a Bot opens its
 * files beside that conversation.
 */
export function BotTaskView({ task }: { task: BotTask }) {
  const shell = useShell();
  const { data: agents } = useAgents();
  const { data: schedules } = useSchedules();
  const create = useCreateSession();
  const tabKey = botTaskKey(task);
  const [text, setText] = useDraft(shell.drafts, `${tabKey}:text`);
  const list = agents?.items ?? [];
  const assistant = list.find((a) => a.is_owner_assistant);
  const schedule =
    task.kind === "editsched" ? (schedules?.items ?? []).find((s) => s.id === task.scheduleId) : undefined;
  const agentId = task.kind === "editbot" || task.kind === "newsched" ? task.agentId : undefined;
  const agent = agentId ? list.find((a) => a.id === agentId) : undefined;

  if (agents && !assistant) return <p className="empty">没有能办这件事的助手</p>;
  if (agents && agentId && !agent) return <p className="empty">找不到这个助手</p>;
  if (schedules && task.kind === "editsched" && !schedule) return <p className="empty">找不到这个定时任务</p>;

  const heading =
    task.kind === "editbot"
      ? `「${agent?.name ?? ""}」要改什么？`
      : task.kind === "newsched"
        ? `让「${agent?.name ?? ""}」定时做什么？`
        : task.kind === "editsched"
          ? `「${schedule?.title ?? ""}」要改什么？`
          : "新助手负责什么？";

  const submit = async (body: string): Promise<boolean> => {
    // Until the Bot / schedule is known the prefix could not name it.
    if (!assistant || (agentId && !agent) || (task.kind === "editsched" && !schedule)) return false;
    const prefix = botTaskPrefix(task, {
      agent: agent ? { id: agent.id, name: agent.name } : undefined,
      schedule: schedule ? { id: schedule.id, title: schedule.title } : undefined,
    });
    try {
      const s = await create.mutateAsync({
        kind: "conversation",
        agent_id: assistant.id,
        prompt: `${prefix}${body}`,
        task: true,
        read_only: false,
      });
      shell.closeTab(tabKey);
      shell.openSession(s.id);
      return true;
    } catch {
      shell.toast("没能开始，写的内容还在");
      return false;
    }
  };

  return (
    <div className="body" data-sk={tabKey}>
      <div className="page narrow asksetup">
        <h1>{heading}</h1>
        <Composer
          value={text}
          onChange={setText}
          big
          autoFocus
          placeholder={PLACEHOLDER[task.kind]}
          onSend={submit}
          left={
            assistant ? (
              <span className="pick static">
                <Aic actor={agentRef(assistant)} size="sm" />
                {assistant.name}来办
              </span>
            ) : null
          }
        />
      </div>
    </div>
  );
}
