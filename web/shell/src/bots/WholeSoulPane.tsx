import { useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { PaneHead } from "../frame/Page";
import { EditableDoc } from "../ui/EditableDoc";

/** A Bot's instructions as one text, headings included. */
export function WholeSoulPane({ bot, body, back }: { bot: Agent; body: string; back: () => void }) {
  const update = useUpdateAgent().mutateAsync;
  return (
    <>
      <PaneHead title="整份说明" back={back} />
      <EditableDoc text={body} name="SOUL.md" onSave={(persona) => update({ agentId: bot.id, body: { persona } })}>
        <p className="path">
          <span>每个「## 标题」是左边的一段</span>
        </p>
      </EditableDoc>
    </>
  );
}
