import { useSchedules } from "../api/queries";
import type { Agent } from "../api/types";
import { RuleRow, useRuleDialog } from "../rules/RuleRow";
import { Button } from "../ui/controls";
import { Card, Section } from "../ui/rows";
import { BotFrame } from "./BotFrame";

/** What a Bot does without being asked. */
export function BotAuto({ bot }: { bot: Agent }) {
  const all = useSchedules().data?.items;
  // A plugin's own chores belong to the plugin's page.
  const rules = (all ?? []).filter((s) => s.agent_id === bot.id && s.kind !== "job");
  const { open, dialog } = useRuleDialog();
  return (
    <BotFrame bot={bot} tab="auto">
      <Section
        title="自己动手"
        about="不用你开口，到时候它就做"
        right={
          <Button kind="quiet" icon="plus" onClick={() => open({ botId: bot.id })}>
            添加
          </Button>
        }
      />
      <Card empty={all ? "还没有。比如每天早上汇总，或者来了新评论就先看一眼。" : ""}>
        {rules.map((r) => (
          <RuleRow key={r.id} rule={r} />
        ))}
      </Card>
      {dialog}
    </BotFrame>
  );
}
