import { useState } from "react";
import { Button } from "../ui/controls";
import { Dialog } from "../ui/Dialog";
import { FieldRow, initialValues, missingFields } from "../ui/fields";
import { useStillHere } from "../ui/useStillHere";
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
  slow,
  onClose,
  onDone,
}: DialogSpec & { onClose: () => void; onDone: (values: Record<string, unknown> | null) => void }) {
  const shell = useShell();
  const [first] = useState(() => initialValues(fields, given));
  const [values, setValues] = useState(first);
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const here = useStillHere();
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
        if (!here()) {
          shell.failed(error, failed);
          return onDone(null);
        }
        setBusy(false);
        return setProblem(reasonOf(error, failed));
      }
    }
    onClose();
    onDone(values);
  };
  const close = () => {
    onClose();
    // What is being done already is not cancelled by this.
    if (!busy) onDone(null);
  };
  const typed = fields.filter((f) => values[f.key] !== first[f.key]);
  // Several lines are not lost to one key.
  const long = typed.some((f) => String(values[f.key]).trim().includes("\n"));
  return (
    <Dialog label={title} filled={typed.length > 0} stays={busy ? !slow : long} onClose={close}>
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
          <Button size="md" disabled={busy && !slow} onClick={close}>
            {busy && slow ? "先关上" : "取消"}
          </Button>
          <Button size="md" kind={danger ? "danger" : "pri"} submit busy={busy}>
            {confirm}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
