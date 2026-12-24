import { useState } from "react";
import { usePluginEvents } from "../api/plugins";
import { useAgents, useDeleteSchedule, useUpdateSchedule } from "../api/queries";
import type { Schedule } from "../api/types";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { IconButton, Switch } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import { shortWhen } from "../ui/when";
import { RuleDialog, type RuleSpec } from "./RuleDialog";

export function useRuleDialog() {
  const [spec, setSpec] = useState<RuleSpec | null>(null);
  return { open: setSpec, dialog: spec ? <RuleDialog {...spec} onClose={() => setSpec(null)} /> : null };
}

/** One thing a Bot does without being asked: when, what, and whether it is on. */
export function RuleRow({ rule, showBot }: { rule: Schedule; showBot?: boolean }) {
  const shell = useShell();
  const event = usePluginEvents().data?.items.find((e) => e.id === rule.event);
  const bots = useAgents().data?.items;
  const update = useUpdateSchedule().mutateAsync;
  const remove = useDeleteSchedule().mutateAsync;
  const { open, dialog } = useRuleDialog();
  const bot = bots?.find((b) => b.id === rule.agent_id);
  const erase = async () => {
    if (!(await shell.ask({ title: "删除自动化？", note: rule.message, confirm: "删除", danger: true }))) return;
    await remove(rule.id).catch((error: unknown) => shell.failed(error));
  };
  return (
    <div className="row rule">
      <span className="when">
        {event ? (
          <PluginMark icon={event.icon} id={event.plugin_id} />
        ) : (
          <span className="tm">
            <Icon name={rule.event ? "plug" : "clock"} />
          </span>
        )}
        <span className="el">{event ? event.title : rule.event ? "插件未启用" : rule.when}</span>
      </span>
      <span className="x el" title={rule.last_run_at ? `上次运行 ${shortWhen(rule.last_run_at)}` : "未运行"}>
        {showBot ? <BotMark bot={bot} /> : null} {rule.message?.trim() || rule.title}
      </span>
      <Switch
        on={rule.enabled}
        label={rule.title}
        onChange={(enabled) => void update({ id: rule.id, body: { enabled } }).catch((error: unknown) => shell.failed(error))}
      />
      <IconButton
        small
        icon="more"
        label={`「${rule.title}」的更多操作`}
        aria-haspopup="menu"
        onClick={(e) =>
          shell.menu(e.currentTarget, [
            { label: "编辑", icon: <Icon name="edit" />, run: () => open({ rule }) },
            "-",
            { label: "删除", icon: <Icon name="close" />, bad: true, run: () => void erase() },
          ])
        }
      />
      {dialog}
    </div>
  );
}
