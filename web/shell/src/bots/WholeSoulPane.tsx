import { useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { PaneHead } from "../frame/Page";
import { EditableDoc } from "../ui/EditableDoc";

/** A Bot's instructions as one text, headings included. */
export function WholeSoulPane({ bot, body, back }: { bot: Agent; body: string; back: () => void }) {
  const update = useUpdateAgent().mutateAsync;
  return (
    <>
      <PaneHead title="指令全文" back={back} />
      <EditableDoc text={body} name="SOUL.md" onSave={(persona) => update({ agentId: bot.id, body: { persona } })}>
        <p className="path">
          <span>每个「## 标题」对应左侧的一段</span>
        </p>
      </EditableDoc>
    </>
  );
}
