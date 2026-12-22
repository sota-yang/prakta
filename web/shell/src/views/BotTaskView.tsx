import { useAgents, useCreateSession, useSchedules } from "../api/queries";
import { NewView, type NewSelection } from "../components/NewView";
import { agentRef } from "../app/lookups";
import { useDraft } from "../app/drafts";
import { useShell } from "../app/shellContext";

const SELECTION: NewSelection = {
  who: "",
  project: null,
  branch: null,
  newBranch: "",
  model: null,
  effort: null,
  readOnly: false,
};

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
  newbot: "描述这个 Bot 负责什么，例如：每天早上汇总飞书群里的未读消息，整理成要点发给我",
  editbot: "描述要修改的地方，例如：回复更简短；遇到退款问题先问我",
  newsched: "描述要定时做的事和时间，例如：每个工作日 9 点汇总昨天的群消息发给我",
  editsched: "描述要修改的地方，例如：改到每周一 10 点；只发给我",
};

/**
 * 新建 Bot / 编辑 Bot / 新建定时任务 / 编辑定时任务: a new conversation with
 * the owner's assistant about one Bot or schedule. Editing a Bot opens its
 * files in the right pane beside it.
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

  if (agents && !assistant) return <div className="body empty">没有可用的助理 Bot</div>;
  if (agents && agentId && !agent) return <div className="body empty">找不到这个 Bot</div>;
  if (schedules && task.kind === "editsched" && !schedule) return <div className="body empty">找不到这个定时任务</div>;

  const heading =
    task.kind === "editbot"
      ? `编辑「${agent?.name ?? ""}」`
      : task.kind === "newsched"
        ? `新建定时任务 · ${agent?.name ?? ""}`
        : task.kind === "editsched"
          ? `编辑定时任务「${schedule?.title ?? ""}」`
          : "新建 Bot";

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
      if (task.kind === "editbot") shell.go(`s:${s.id}`, new URLSearchParams({ pane: "afiles", agent: task.agentId }));
      else shell.openSession(s.id);
      return true;
    } catch {
      shell.toast("创建对话失败，草稿已保留");
      return false;
    }
  };

  return (
    <div className="body" data-sk={tabKey}>
      <NewView
        heading={heading}
        placeholder={PLACEHOLDER[task.kind]}
        selection={SELECTION}
        who={assistant ? agentRef(assistant) : undefined}
        text={text}
        onTextChange={setText}
        onSubmit={submit}
      />
    </div>
  );
}
