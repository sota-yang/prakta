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
        title="自动化"
        right={
          <Button kind="quiet" icon="plus" onClick={() => open({ botId: bot.id })}>
            添加
          </Button>
        }
      />
      <Card empty={all ? "暂无自动化" : ""}>
        {rules.map((r) => (
          <RuleRow key={r.id} rule={r} />
        ))}
      </Card>
      {dialog}
    </BotFrame>
  );
}
