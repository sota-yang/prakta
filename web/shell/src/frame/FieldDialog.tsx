import { useEffect, useRef, useState } from "react";
import { Button } from "../ui/controls";
import { Dialog } from "../ui/Dialog";
import { FieldRow, initialValues, missingFields } from "../ui/fields";
import { reasonOf, useShell, type DialogSpec } from "./shell";

/** A question with fields, answered or cancelled. */
export function FieldDialog({
  title,
  note,
  fields = [],
  values: given,
  confirm = "好",
  danger,
  submit,
  failed,
  onDone,
}: DialogSpec & { onDone: (values: Record<string, unknown> | null) => void }) {
  const shell = useShell();
  const [first] = useState(() => initialValues(fields, given));
  const [values, setValues] = useState(first);
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);
  const missing = missingFields(fields, values);
  const send = async () => {
    if (busy) return;
    if (missing.length) return setAsked(true);
    if (submit) {
      setBusy(true);
      setProblem("");
      try {
        await submit(values);
      } catch (error) {
        if (!here.current) return shell.failed(error, failed);
        setBusy(false);
        return setProblem(reasonOf(error, failed));
      }
    }
    onDone(values);
  };
  return (
    <Dialog label={title} filled={fields.some((f) => values[f.key] !== first[f.key])} onClose={() => onDone(null)}>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void send();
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
        {problem ? (
          <p className="bad" role="alert">
            {problem}
          </p>
        ) : null}
        <div className="acts r">
          <Button size="md" onClick={() => onDone(null)}>
            取消
          </Button>
          <Button size="md" kind={danger ? "danger" : "pri"} submit busy={busy}>
            {confirm}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
