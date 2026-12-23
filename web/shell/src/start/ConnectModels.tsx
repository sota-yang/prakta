import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, must } from "../api/client";
import { qk } from "../api/liveCache";
import { usePluginSettings, usePlugins, useSetPluginEnabled } from "../api/queries";
import { useRefreshModels } from "../api/settings";
import type { Plugin, PluginSettings } from "../api/types";
import { Page } from "../frame/Page";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { stateOf } from "../plugins/state";
import { missingSettings } from "../plugins/useConnect";
import { Button } from "../ui/controls";
import { FieldRow, initialValues, missingFields, type Field } from "../ui/fields";
import { Logo, PluginMark } from "../ui/marks";
import { Card } from "../ui/rows";

/** Connects the first source of models. What can be one is any plugin that brings models. */
export function ConnectModels() {
  const sources = usePlugins().data?.items.filter((p) => p.brings?.includes("models")) ?? [];
  const [picked, setPicked] = useState("");
  const source = sources.find((p) => p.id === picked) ?? sources[0];
  return (
    <Page>
      <div className="page center first">
        <Logo size="xl" />
        <h1>先给它接上模型</h1>
        <p className="lead">接上以后，剩下的由你的 Bot 带着你设置。</p>
        {sources.length > 1 ? (
          <div className="card pickers" role="radiogroup" aria-label="从哪里接模型">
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
        {source ? <SourceForm key={source.id} source={source} /> : null}
        <div className="acts mt c">
          <Button kind="quiet" onClick={() => go("plugins")}>
            用别的插件接
          </Button>
        </div>
      </div>
    </Page>
  );
}

function SourceForm({ source }: { source: Plugin }) {
  const settings = usePluginSettings(source.id).data as PluginSettings | undefined;
  // One that was filled in before and does not work is filled in again from what it has.
  const [fields, setFields] = useState<Field[] | null>(null);
  if (settings && !fields) {
    const all = [...((settings.fields ?? []) as unknown as Field[]), ...((settings.secret_fields ?? []) as unknown as Field[]).map((f) => ({ ...f, type: "secret" as const, stored: settings.secrets_configured?.includes(f.key) }))];
    const missing = missingSettings(settings);
    setFields(missing.length ? missing : all.filter((f) => f.required));
  }
  return settings && fields ? <FilledIn source={source} fields={fields} values={settings.values as Record<string, unknown>} /> : null;
}

function FilledIn({ source, fields, values: given }: { source: Plugin; fields: Field[]; values: Record<string, unknown> }) {
  const shell = useShell();
  const qc = useQueryClient();
  const enable = useSetPluginEnabled().mutateAsync;
  const refresh = useRefreshModels().mutateAsync;
  const [values, setValues] = useState(() => initialValues(fields, given));
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const missing = missingFields(
    fields.filter((f) => !f.stored),
    values,
  );

  const connect = async () => {
    setAsked(true);
    if (missing.length) return;
    setBusy(true);
    setProblem("");
    try {
      // A secret left empty keeps the stored one.
      const body = Object.fromEntries(Object.entries(values).filter(([, v]) => v !== ""));
      must(await api.PUT("/api/plugins/{pluginId}/settings", { params: { path: { pluginId: source.id } }, body }));
      if (stateOf(source) !== "on") await enable({ pluginId: source.id, enabled: true });
      const now = await refresh();
      const mine = now.sources.find((s) => s.plugin_id === source.id);
      if (mine?.model_count) go("start");
      else setProblem(mine?.error || "接上了，但它没有列出模型");
    } catch (error) {
      shell.failed(error, "没接上，请重试");
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: qk.pluginSettings(source.id) });
    }
  };

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void connect();
      }}
    >
      <Card>
        {fields.map((f) => (
          <FieldRow
            key={f.key}
            field={f}
            value={values[f.key]}
            live
            problem={asked && missing.includes(f) ? "这一项要填" : null}
            onChange={(v) => setValues((all) => ({ ...all, [f.key]: v }))}
          />
        ))}
      </Card>
      {problem ? (
        <p className="none bad" role="alert">
          没接上：{problem}
        </p>
      ) : null}
      <div className="acts mt c">
        <Button kind="pri" size="lg" submit busy={busy}>
          {busy ? "在连接" : "接上"}
        </Button>
      </div>
    </form>
  );
}
