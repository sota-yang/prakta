import { useState } from "react";
import { useAgents, useProjects } from "../api/queries";
import { useOpenTask } from "../api/tasks";
import { Composer } from "../conversation/Composer";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { ModelPick, type ModelValue } from "../models/ModelPick";
import { Pick } from "../ui/controls";
import { BotMark } from "../ui/marks";

/** Says what to do and to whom; a task opens and is shown. */
export function NewTaskBox({
  label,
  draft = "new",
  rows,
  projectId,
  autoFocus,
}: {
  label: string;
  draft?: string;
  rows?: number;
  projectId?: string;
  autoFocus?: boolean;
}) {
  const shell = useShell();
  const bots = (useAgents().data?.items ?? []).filter((b) => !b.paused);
  const branch = useProjects().data?.items.find((p) => p.id === projectId)?.default_branch;
  const openTask = useOpenTask().mutateAsync;
  const [botId, setBotId] = useState<string | null>(null);
  const [model, setModel] = useState<ModelValue>({});
  const bot = bots.find((b) => b.id === botId) ?? bots.find((b) => b.is_owner_assistant) ?? bots[0];
  return (
    <Composer
      draft={draft}
      label={label}
      rows={rows}
      autoFocus={autoFocus}
      botId={bot?.id}
      files={projectId && branch ? { projectId, branch } : null}
      onSend={async (prompt) => {
        const task = await openTask({ prompt, bot_id: bot?.id, project_id: projectId, ...model });
        go(path("t", task.id));
      }}
      left={
        <Pick
          label={`Bot：${bot?.name ?? ""}`}
          onOpen={(at) =>
            shell.menu(
              at,
              bots.map((b) => ({
                label: b.name,
                detail: b.description ?? undefined,
                icon: <BotMark bot={b} />,
                on: b.id === bot?.id,
                run: () => setBotId(b.id),
              })),
              { heading: "Bot" },
            )
          }
        >
          <BotMark bot={bot} />
          <span className="el">{bot?.name}</span>
        </Pick>
      }
      model={<ModelPick value={model} above={bot?.model_picked ? { model: bot.model, effort: bot.effort } : undefined} onChange={(change) => setModel((now) => ({ ...now, ...change }))} />}
    />
  );
}
