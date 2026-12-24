import { useState, type ReactNode } from "react";
import { useSetAgentPlugin } from "../api/plugins";
import { cjkSpace, type ActionMode, type Agent, type AgentPlugin } from "../api/types";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { cx, Segmented, Switch } from "../ui/controls";
import { FieldRow, type Field } from "../ui/fields";
import { Row } from "../ui/rows";

const MODES: ReadonlyArray<readonly [ActionMode, string]> = [
  ["allow", "自动执行"],
  ["ask", "需确认"],
  ["off", "禁用"],
];

/** `需确认：合并、重新运行；禁用：关闭` */
function limitsOf(plugin: AgentPlugin): string {
  return MODES.slice(1)
    .flatMap(([mode, label]) => {
      const titles = plugin.actions.filter((a) => a.mode === mode).map((a) => a.title);
      return titles.length ? [`${label}：${titles.join("、")}`] : [];
    })
    .join("；");
}

const aboutOf = (plugin: AgentPlugin) => (plugin.engine ? "编码 Agent" : plugin.actions.length ? limitsOf(plugin) || "全部自动执行" : plugin.desc);

/** What one Bot may use of one plugin; the same row on the Bot's page and on the plugin's. */
export function GrantRow({ bot, plugin, mark, title, children }: { bot: Agent; plugin: AgentPlugin; mark: ReactNode; title: string; children?: ReactNode }) {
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
            <small className="el">{plugin.on ? aboutOf(plugin) : "未启用"}</small>
          </span>
          {details ? <Icon name="chev" /> : null}
        </button>
        {children}
        <Switch on={plugin.on} label={cjkSpace(`允许${bot.name}使用${plugin.name}`)} onChange={(on) => change({ on })} />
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
