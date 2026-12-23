import { useModels, useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { BOT_SOURCE, botSource, modelLabel } from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { ModelButton } from "./ModelPicker";

/** The one model an assistant answers with in every conversation, changed in place. */
export function AssistantModel({ agent }: { agent: Agent }) {
  const shell = useShell();
  const { data: models } = useModels();
  const update = useUpdateAgent();
  const source = botSource(models, agent);
  const value = { source: BOT_SOURCE, model: agent.model, effort: null };
  if (source.models.length < 2) {
    return (
      <span className="pick static" title="还没有别的模型可选，在 设置 → 模型来源 里添加">
        <span className="el">{modelLabel([source], value)}</span>
      </span>
    );
  }
  return (
    <ModelButton
      sources={[source]}
      value={value}
      note={`「${agent.name}」的所有对话都用它，下次回复起生效`}
      onChange={(v) =>
        update.mutate(
          { agentId: agent.id, body: { model: v.model } },
          { onError: () => shell.toast("修改失败，这个助手的设定文件可能写错了") },
        )
      }
    />
  );
}
