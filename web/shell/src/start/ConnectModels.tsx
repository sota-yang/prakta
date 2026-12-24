import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, must } from "../api/client";
import { qk } from "../api/liveCache";
import { useConnectPlugin } from "../api/plugins";
import { usePluginSettings, usePlugins } from "../api/queries";
import { useRefreshModels } from "../api/settings";
import type { Plugin, PluginSettings } from "../api/types";
import { reasonOf } from "../frame/shell";
import { filledIn, settingFields } from "../plugins/settingFields";
import { Button } from "../ui/controls";
import { FieldRow, initialValues, missingFields, type Field } from "../ui/fields";
import { PluginMark } from "../ui/marks";
import { Card } from "../ui/rows";
import { StartStep } from "./StartPage";

/** Connects the first source of models: the one Prakta comes with, or any other plugin that brings models. */
export function ConnectModels({ onDone }: { onDone: () => void }) {
  const sources = usePlugins().data?.items.filter((p) => p.brings?.includes("models")).sort((a, b) => Number(b.included) - Number(a.included)) ?? [];
  const [picked, setPicked] = useState("");
  const [others, setOthers] = useState(false);
  const source = sources.find((p) => p.id === picked) ?? sources[0];
  return (
    <StartStep step={1} title="连接模型服务">
      {others ? (
        <div className="card pickers" role="radiogroup" aria-label="模型服务">
          {sources.map((p) => (
            <button key={p.id} type="button" className="line tr" role="radio" aria-checked={p === source} onClick={() => setPicked(p.id)}>
              <PluginMark icon={p.icon} id={p.id} size="l" />
              <span className="x">
                <span>{p.name}</span>
                <small>{p.desc}</small>
              </span>
              <span className="rad" />
            </button>
          ))}
        </div>
      ) : null}
      {source ? <SourceForm key={source.id} source={source} onDone={onDone} /> : null}
      {!others && sources.length > 1 ? (
        <Button kind="quiet" className="mt" onClick={() => setOthers(true)}>
          其他模型服务
        </Button>
      ) : null}
    </StartStep>
  );
}

function SourceForm({ source, onDone }: { source: Plugin; onDone: () => void }) {
  const settings = usePluginSettings(source.id).data as PluginSettings | undefined;
  const fields = settings && settingFields(settings).filter((f) => f.required);
  return fields ? <Form pluginId={source.id} fields={fields} values={settings.values} onDone={onDone} /> : null;
}

function Form({ pluginId, fields, values: given, onDone }: { pluginId: string; fields: Field[]; values: Record<string, unknown>; onDone: () => void }) {
  const qc = useQueryClient();
  const check = useConnectPlugin().mutateAsync;
  const refresh = useRefreshModels().mutateAsync;
  const [values, setValues] = useState(() => initialValues(fields, given));
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const missing = missingFields(
    fields.filter((f) => !f.stored),
    values,
  );

  /** What is in the way of the models, or nothing. */
  const connect = async (): Promise<string> => {
    must(await api.PUT("/api/plugins/{pluginId}/settings", { params: { path: { pluginId } }, body: filledIn(fields, values) }));
    void qc.invalidateQueries({ queryKey: qk.pluginSettings(pluginId) });
    const { ok, text } = await check(pluginId);
    if (!ok) return text;
    const source = (await refresh()).sources.find((s) => s.plugin_id === pluginId);
    return source?.model_count ? "" : source?.error || "没有可用的模型";
  };
  const submit = async () => {
    setAsked(true);
    if (missing.length) return;
    setBusy(true);
    setProblem("");
    const now = await connect().catch((error: unknown) => reasonOf(error, "请重试"));
    setBusy(false);
    setProblem(now);
    if (!now) onDone();
  };

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Card>
        {fields.map((f) => (
          <FieldRow
            key={f.key}
            field={f}
            value={values[f.key]}
            live
            problem={asked && missing.includes(f) ? "必填" : null}
            onChange={(v) => setValues((all) => ({ ...all, [f.key]: v }))}
          />
        ))}
      </Card>
      {problem ? (
        <p className="none bad" role="alert">
          连接失败：{problem}
        </p>
      ) : null}
      <div className="acts mt c">
        <Button kind="pri" size="lg" submit busy={busy}>
          {busy ? "连接中" : "连接"}
        </Button>
      </div>
    </form>
  );
}
