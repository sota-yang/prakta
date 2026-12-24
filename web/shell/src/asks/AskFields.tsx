import { useState } from "react";
import { usePluginSettings, useSavePluginSettings } from "../api/queries";
import type { AskFields as Asked, PluginSettings } from "../api/types";
import { useShell } from "../frame/shell";
import { filledIn, settingFields } from "../plugins/settingFields";
import { Button } from "../ui/controls";
import { blankFields, FieldRow, initialValues, missingFields, type Field } from "../ui/fields";
import { Card } from "../ui/rows";

interface Asking {
  asked: Asked;
  busy: boolean;
  /** What the Bot is told: never a value, only what was filled in. */
  onDone: (answer: string) => void;
}

/** Settings a question asks for. They go to the plugin, and none of them into the conversation. */
export function AskFields({ asked, busy, onDone }: Asking) {
  // The Bot may have filled some in just now.
  const { data, isFetching, isError, refetch } = usePluginSettings(asked.plugin_id, { fresh: true });
  const settings = data as PluginSettings | undefined;
  if (settings) {
    const fields = settingFields(settings).filter((f) => asked.keys.includes(f.key));
    return <Form pluginId={asked.plugin_id} fields={fields} saved={settings.values} busy={busy} onDone={onDone} />;
  }
  if (!isError || isFetching) return null;
  return (
    <p className="none" role="alert">
      加载失败
      <button type="button" className="tx" onClick={() => void refetch()}>
        重试
      </button>
    </p>
  );
}

interface FormProps extends Pick<Asking, "busy" | "onDone"> {
  pluginId: string;
  fields: Field[];
  /** As they are now; what is typed here goes before it. */
  saved: Record<string, unknown>;
}

function Form({ pluginId, fields, saved, busy, onDone }: FormProps) {
  const shell = useShell();
  const save = useSavePluginSettings(pluginId);
  const [typed, setTyped] = useState<Record<string, unknown>>({});
  const values = { ...initialValues(fields, saved), ...typed };
  const [tried, setTried] = useState(false);
  const missing = missingFields(fields, values);
  const blank = blankFields(fields, values);
  // Said apart: a key that is there already may be the one that was refused.
  const kept = fields.filter((f) => f.stored && !values[f.key]);
  const nothing = blank.length + kept.length === fields.length;
  const submit = async () => {
    setTried(true);
    if (missing.length || nothing) return;
    try {
      await save.mutateAsync(filledIn(fields, values));
      const those = (what: string, of: Field[]) => (of.length ? `，${what}：${of.map((f) => f.title).join("、")}` : "");
      onDone(`已填写${those("未修改", kept)}${those("留空", blank)}`);
    } catch (error) {
      shell.failed(error, "保存失败，请重试");
    }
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
            problem={tried && missing.includes(f) ? "必填" : null}
            onChange={(v) => setTyped((all) => ({ ...all, [f.key]: v }))}
          />
        ))}
      </Card>
      {tried && nothing && !missing.length ? (
        <p className="none bad" role="alert">
          请至少填写一项
        </p>
      ) : null}
      <div className="acts mt">
        <Button kind="pri" submit busy={busy || save.isPending}>
          保存
        </Button>
        <Button kind="quiet" disabled={busy || save.isPending} onClick={() => onDone("暂不填写")}>
          暂不填写
        </Button>
      </div>
    </form>
  );
}
