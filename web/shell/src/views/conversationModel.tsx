import { useState, type ReactNode } from "react";
import {
  useCreateSession,
  useGeneralSettings,
  useUpdateSession,
  useWorkers,
} from "../api/queries";
import type { Agent, Session } from "../api/types";
import {
  modelLabel,
  tiersWithin,
  workerSources,
  type ModelSource,
  type ModelValue,
} from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { AssistantModel } from "../components/AssistantModel";
import { Button } from "../components/controls";
import { ModelButton } from "../components/ModelPicker";
import { Icon } from "../icons";

/**
 * The model of a conversation under way. A coding agent changes its own model
 * from the next message on. Another agent's model cannot join the
 * conversation, so it waits, said out loud, until the next message starts a
 * conversation of its own on the same branch. An assistant has one model for
 * all its conversations.
 */
export function useConversationModel({
  session,
  agent,
  workspace,
  onStarted,
}: {
  session: Session | undefined;
  agent: Agent | undefined;
  workspace?: { branch: string; mainCheckout: boolean };
  onStarted: (session: Session) => void;
}): { button: ReactNode; notice: ReactNode; start?: (text: string) => Promise<boolean> } {
  const shell = useShell();
  const { data: workers } = useWorkers();
  const { data: general } = useGeneralSettings();
  const updateSession = useUpdateSession();
  const create = useCreateSession();
  const [other, setOther] = useState<ModelValue | null>(null);
  if (!session) return { button: null, notice: null };

  if (session.actor.kind !== "worker") return { button: agent ? <AssistantModel agent={agent} /> : null, notice: null };

  const workerId = session.worker ?? session.actor.id;
  const all = workerSources(workers?.items ?? []);
  const own = all.filter((s) => s.id === workerId);
  const live = session.status === "running" || session.status === "waiting";
  const canHandOver = !!workspace && !live && !session.own_terminal;
  const others: ModelSource[] = canHandOver
    ? all.filter((s) => s.id !== workerId).map((s) => ({ ...s, note: "会另开一个对话接着做" }))
    : [];
  const next = canHandOver ? other : null;
  const value: ModelValue | null =
    next ?? (session.model ? { source: workerId, model: session.model, effort: session.effort ?? null } : null);
  const sources = [...own, ...others];
  if (session.own_terminal || session.workspace_gone || !sources.length) {
    return {
      notice: null,
      button: session.model ? (
        <span className="pick static">
          <span className="el">{modelLabel(all, value)}</span>
        </span>
      ) : null,
    };
  }
  const nextName = others.find((s) => s.id === next?.source)?.label;
  return {
    button: (
      <ModelButton
        sources={sources}
        value={value}
        tiers={tiersWithin(own[0], general?.quick_tiers ?? [])}
        note={live ? "正在做的这一轮不变，做完后生效" : "下一条消息起生效"}
        onChange={(v) => {
          if (v.source !== workerId) {
            setOther(v);
            return;
          }
          setOther(null);
          updateSession.mutate(
            { sessionId: session.id, body: { model: v.model, effort: v.effort } },
            { onError: () => shell.toast("换模型失败，请重试") },
          );
        }}
      />
    ),
    notice: next ? (
      <div className="docknote" role="status">
        <Icon name="edit" />
        <span>
          下一条消息会交给 {nextName}，另开一个对话。它看得到这里的改动，看不到前面聊过的内容，请把要求说完整。
        </span>
        <Button size="sm" variant="quiet" onClick={() => setOther(null)}>
          取消
        </Button>
      </div>
    ) : null,
    start: next
      ? async (text) => {
          try {
            const inPlace = workspace!.mainCheckout;
            const s = await create.mutateAsync({
              kind: "worker",
              worker: next.source,
              prompt: text,
              task: false,
              project_id: session.place.project_id,
              branch: { mode: "existing", name: workspace!.branch },
              model: next.model,
              effort: next.effort,
              read_only: inPlace,
              in_place: inPlace,
              machine_id: session.machine_id ?? null,
            });
            setOther(null);
            onStarted(s);
            return true;
          } catch {
            shell.toast(`${nextName} 没能启动，草稿已保留`);
            return false;
          }
        }
      : undefined,
  };
}
