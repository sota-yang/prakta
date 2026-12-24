import { useState } from "react";
import { usePluginSettings, useSavePluginSettings } from "../api/queries";
import type { AskFields as Asked, PluginSettings } from "../api/types";
import { useShell } from "../frame/shell";
import { filledIn, settingFields } from "../plugins/settingFields";
import { Button } from "../ui/controls";
import { FieldRow, initialValues, missingFields, type Field } from "../ui/fields";
import { Card } from "../ui/rows";

/** Settings a question asks for. They go to the plugin; the answer only says that they are filled in. */
export function AskFields({ asked, busy, onSaved }: { asked: Asked; busy: boolean; onSaved: () => void }) {
  const settings = usePluginSettings(asked.plugin_id).data as PluginSettings | undefined;
  const fields = settings && settingFields(settings).filter((f) => asked.keys.includes(f.key));
  return fields ? <Form pluginId={asked.plugin_id} fields={fields} values={settings.values} busy={busy} onSaved={onSaved} /> : null;
}

interface FormProps {
  pluginId: string;
  fields: Field[];
  values: Record<string, unknown>;
  busy: boolean;
  onSaved: () => void;
}

function Form({ pluginId, fields, values: given, busy, onSaved }: FormProps) {
  const shell = useShell();
  const save = useSavePluginSettings(pluginId);
  const [values, setValues] = useState(() => initialValues(fields, given));
  const [asked, setAsked] = useState(false);
  const missing = missingFields(
    fields.filter((f) => !f.stored),
    values,
  );
  const submit = async () => {
    setAsked(true);
    if (missing.length) return;
    try {
      await save.mutateAsync(filledIn(fields, values));
      onSaved();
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
            problem={asked && missing.includes(f) ? "必填" : null}
            onChange={(v) => setValues((all) => ({ ...all, [f.key]: v }))}
          />
        ))}
      </Card>
      <div className="acts mt">
        <Button kind="pri" submit busy={busy || save.isPending}>
          保存
        </Button>
      </div>
    </form>
  );
}
