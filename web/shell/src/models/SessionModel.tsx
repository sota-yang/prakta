import { useAgents, useUpdateAgent, useUpdateSession, useWorkers } from "../api/queries";
import type { Agent, Session } from "../api/types";
import { useShell } from "../frame/shell";
import { ModelPick, type ModelValue } from "./ModelPick";

const picked = (own: { model_picked?: boolean; model?: string | null; effort?: ModelValue["effort"] }): ModelValue =>
  own.model_picked ? { model: own.model, effort: own.effort } : {};

/** The model of one task or Worker, from its next message on. */
export function SessionModel({ session }: { session: Session }) {
  const shell = useShell();
  const update = useUpdateSession().mutateAsync;
  const bot = useAgents().data?.items.find((b) => b.id === session.agent_id);
  const engine = useWorkers().data?.items.find((w) => w.id === session.worker);
  if (session.worker && !engine) return null;
  return (
    <ModelPick
      value={engine ? { model: session.model, effort: session.effort } : picked(session)}
      above={bot && !engine ? picked(bot) : undefined}
      engine={engine}
      onChange={(body) => void update({ sessionId: session.id, body }).catch((error: unknown) => shell.failed(error, "切换失败，请重试"))}
    />
  );
}

/** The model a Bot uses wherever nothing else was picked. */
export function BotModel({ bot }: { bot: Agent }) {
  const shell = useShell();
  const update = useUpdateAgent().mutateAsync;
  return (
    <ModelPick
      value={picked(bot)}
      onChange={(body) => void update({ agentId: bot.id, body }).catch((error: unknown) => shell.failed(error, "切换失败，请重试"))}
    />
  );
}
