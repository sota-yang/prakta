import { useState } from "react";
import { ApiError } from "../api/client";
import { useUndoSetupChange } from "../api/setup";
import type { SetupChange, SetupChangeField } from "../api/types";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";
import { textChanges } from "../ui/diff";

/** Lines shown before the rest is asked for. */
const LINES = 12;

/** What the main Bot changed in one turn, and the way back. */
export function ChangeCard({ change }: { change: SetupChange }) {
  const shell = useShell();
  const undo = useUndoSetupChange();
  const [replaced, setReplaced] = useState(false);
  const takeBack = async () => {
    try {
      await undo.mutateAsync(change.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) setReplaced(true);
      else shell.failed(error, "撤销失败，请重试");
    }
  };
  return (
    <section className="chg1" aria-label="变更">
      {change.fields.map((f) => (
        <div key={f.key} className={change.undone ? "undone" : undefined}>
          <small>{f.title}</small>
          {f.long ? <Lines field={f} /> : <Values field={f} />}
        </div>
      ))}
      <div className="acts">
        {change.undone ? (
          <span className="hint">已撤销</span>
        ) : replaced ? (
          <span className="hint">已有更新的修改，无法撤销</span>
        ) : (
          <Button busy={undo.isPending} onClick={() => void takeBack()}>
            撤销
          </Button>
        )}
      </div>
    </section>
  );
}

function Values({ field: { before, after } }: { field: SetupChangeField }) {
  return (
    <p className="vals">
      {before ? <del>{before}</del> : null}
      {after ? <ins>{after}</ins> : <span className="mut">已清空</span>}
    </p>
  );
}

function Lines({ field: { before, after } }: { field: SetupChangeField }) {
  const [all, setAll] = useState(false);
  const lines = textChanges(before, after).flatMap((c, i) => [
    ...(c.under ? [{ key: `${i}`, kind: "h", text: c.under }] : []),
    ...c.gone.map((text, n) => ({ key: `${i}-${n}`, kind: "cut", text })),
    ...c.added.map((text, n) => ({ key: `${i}+${n}`, kind: "ins", text })),
  ]);
  return (
    <div className="lns">
      {(all ? lines : lines.slice(0, LINES)).map((l) => (
        <p key={l.key} className={l.kind}>
          {l.text.replace(/^#+ +/, "")}
        </p>
      ))}
      {lines.length > LINES ? (
        <button type="button" className="tx" onClick={() => setAll(!all)}>
          {all ? "收起" : `展开全部 ${lines.length} 行`}
        </button>
      ) : null}
    </div>
  );
}
