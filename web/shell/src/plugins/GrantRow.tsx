import { useState, type ReactNode } from "react";
import { useSetAgentPlugin } from "../api/plugins";
import type { ActionMode, Agent, AgentPlugin } from "../api/types";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { cx, Segmented, Switch } from "../ui/controls";
import { FieldRow, type Field } from "../ui/fields";
import { Row } from "../ui/rows";

const MODES: ReadonlyArray<readonly [ActionMode, string]> = [
  ["allow", "直接做"],
  ["ask", "先问我"],
  ["off", "不让用"],
];

/** `不能合并；重新跑要先问你` */
function limitsOf(plugin: AgentPlugin): string {
  const titles = (mode: ActionMode) => plugin.actions.filter((a) => a.mode === mode).map((a) => a.title);
  const [off, ask] = [titles("off"), titles("ask")];
  return [off.length ? `不让它：${off.join("、")}` : "", ask.length ? `先问你：${ask.join("、")}` : ""].filter(Boolean).join("；") || "都可以直接用";
}

function aboutOf(plugin: AgentPlugin): string {
  if (plugin.engine) return "干活时可以派给它";
  return plugin.actions.length ? limitsOf(plugin) : plugin.desc || "都可以直接用";
}

/** What one Bot may use of one plugin; the same row on the Bot's page and on the plugin's. */
export function GrantRow({ bot, plugin, mark, title }: { bot: Agent; plugin: AgentPlugin; mark: ReactNode; title: string }) {
  const shell = useShell();
  const [open, setOpen] = useState(false);
  const set = useSetAgentPlugin().mutateAsync;
  const change = (body: Omit<Parameters<typeof set>[0], "agentId" | "pluginId">) =>
    void set({ agentId: bot.id, pluginId: plugin.plugin_id, ...body }).catch((error: unknown) => shell.failed(error));
  const fields = plugin.fields as unknown as Field[];
  const details = plugin.on && (plugin.actions.length > 0 || fields.length > 0);
  return (
    <>
      <div className="row plugrow">
        <button
          type="button"
          className={cx("exp", !plugin.on && "off", !details && "flat")}
          disabled={!details}
          aria-expanded={details ? open : undefined}
          onClick={() => setOpen(!open)}
        >
          {mark}
          <span className="x">
            <span>{title}</span>
            <small className="el">{plugin.on ? aboutOf(plugin) : "没让它用"}</small>
          </span>
          {details ? <Icon name="chev" /> : null}
        </button>
        <Switch on={plugin.on} label={`${bot.name}能用 ${plugin.name}`} onChange={(on) => change({ on })} />
      </div>
      {details && open ? (
        <div className="nest">
          {plugin.actions.map((a) => (
            <Row key={a.id} title={a.title}>
              <Segmented label={a.title} options={MODES} value={a.mode} onChange={(mode) => change({ actions: { [a.id.slice(plugin.plugin_id.length + 1)]: mode } })} />
            </Row>
          ))}
          {fields.map((f) => (
            <FieldRow key={f.key} field={f} value={plugin.values[f.key]} onChange={(value) => change({ values: { [f.key]: value } })} />
          ))}
        </div>
      ) : null}
    </>
  );
}
