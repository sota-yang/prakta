import { useState } from "react";
import { useModels } from "../api/queries";
import type { Effort, Worker } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Pick, Segmented } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import type { MenuEntry } from "../ui/Menu";
import { EFFORTS, effortName } from "./efforts";

/** What was picked; empty parts follow what stands above it. */
export interface ModelValue {
  model?: string | null;
  effort?: Effort | null;
}

function EffortRow({ value, onChange }: { value: Effort | null | undefined; onChange: (effort: Effort) => void }) {
  const [now, setNow] = useState(value);
  return (
    <>
      <p>推理强度</p>
      <Segmented
        label="推理强度"
        options={EFFORTS}
        value={now}
        onChange={(effort) => {
          setNow(effort);
          onChange(effort);
        }}
      />
    </>
  );
}

/**
 * The one box for a model and how hard it thinks. `engine` offers the models of
 * a coding agent instead of a Bot's.
 */
export function ModelPick({
  value,
  above,
  engine,
  onChange,
  disabled,
}: {
  value: ModelValue;
  /** What holds while nothing is picked here; the models' own default when it is not given. */
  above?: ModelValue;
  engine?: Worker;
  /** Only what was picked now, so that an answer still under way undoes nothing; null goes back to `above`. */
  onChange: (change: ModelValue) => void;
  disabled?: boolean;
}) {
  const shell = useShell();
  const config = useModels().data;
  const model =
    value.model || above?.model || (engine ? engine.default_model : config?.default_model) || "";
  const effort = value.effort ?? above?.effort ?? (engine ? engine.default_effort : config?.default_effort);
  const titleOf = (id: string) =>
    (engine ? engine.models.find((m) => m.id === id)?.name : config?.models.find((m) => m.id === id)?.title) ?? id;
  const none = !engine && config && !config.models.length;
  // An engine without a model named here picks one itself.
  const name = none ? "暂无模型" : titleOf(model) || "默认";

  const open = (at: HTMLElement) => {
    const pick = (id: string) => onChange({ model: id });
    const entries: MenuEntry[] = [];
    if (engine) {
      entries.push(...engine.models.map((m) => ({ label: m.name || m.id, on: m.id === model, run: () => pick(m.id) })));
    } else {
      const row = (m: { id: string; title: string; source: string }, hidden = false) => {
        const source = config?.sources.find((s) => s.id === m.source);
        return {
          label: m.title,
          icon: <PluginMark icon={source?.icon} id={source?.plugin_id ?? m.source} />,
          on: m.id === model,
          hidden,
          run: () => pick(m.id),
        };
      };
      const all = config?.models ?? [];
      const usual = all.filter((m) => m.usual || m.id === model);
      if (usual.length) entries.push({ heading: "常用" }, ...usual.map((m) => row(m)));
      for (const source of config?.sources ?? []) {
        const rest = all.filter((m) => m.source === source.id && !usual.includes(m));
        if (rest.length) entries.push({ heading: source.title }, ...rest.map((m) => row(m)));
      }
      if (!all.length) {
        entries.push({ label: "连接模型服务", icon: <Icon name="plus" />, run: () => go("set/model") });
      }
    }
    if (value.model || value.effort) entries.push("-", { label: "恢复默认", run: () => onChange({ model: null, effort: null }) });
    shell.menu(at, entries, {
      top: none ? undefined : <EffortRow value={effort} onChange={(next) => onChange({ effort: next })} />,
      find: !engine && (config?.models.length ?? 0) > 9 ? "搜索模型" : undefined,
    });
  };

  return (
    <Pick label={`模型 ${name}，推理强度${effortName(effort)}`} onOpen={open} disabled={disabled || (!engine && !config)}>
      <span className="el">{name}</span>
      {none ? null : <span className="lv">{effortName(effort)}</span>}
    </Pick>
  );
}
