import { useState } from "react";
import { Button } from "../ui/controls";
import { Dialog } from "../ui/Dialog";
import { FieldRow, initialValues, missingFields } from "../ui/fields";
import type { DialogSpec } from "./shell";

/** A question with fields, answered or cancelled. */
export function FieldDialog({
  title,
  note,
  fields = [],
  values: given,
  confirm = "好",
  danger,
  onDone,
}: DialogSpec & { onDone: (values: Record<string, unknown> | null) => void }) {
  const [values, setValues] = useState(() => initialValues(fields, given));
  const [asked, setAsked] = useState(false);
  const missing = missingFields(fields, values);
  return (
    <Dialog label={title} onClose={() => onDone(null)}>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          if (missing.length) setAsked(true);
          else onDone(values);
        }}
      >
        <h2>{title}</h2>
        {note ? typeof note === "string" ? <p>{note}</p> : note : null}
        <div>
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
        </div>
        <div className="acts r">
          <Button size="md" onClick={() => onDone(null)}>
            取消
          </Button>
          <Button size="md" kind={danger ? "danger" : "pri"} submit>
            {confirm}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
