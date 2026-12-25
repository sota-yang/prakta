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
  const [refused, setRefused] = useState<ApiError>();
  const takeBack = async () => {
    try {
      await undo.mutateAsync(change.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) setRefused(error);
      else shell.failed(error, "撤销失败，请重试");
    }
  };
  return (
    <section className="chg1" aria-label="变更">
      {change.fields.map((f) => (
        <div key={f.key} className={change.undone && !f.not_restored ? "undone" : undefined}>
          <small>
            {f.title}
            {f.not_restored ? "（未恢复）" : null}
          </small>
          {f.long ? <Lines field={f} /> : <Values field={f} />}
        </div>
      ))}
      <div className="acts">
        {change.undone ? (
          <span className="hint">已撤销</span>
        ) : refused ? (
          <>
            <span className="hint">{refused.message}</span>
            {refused.code === "not_kept" ? null : (
              <Button busy={undo.isPending} onClick={() => void takeBack()}>
                重试
              </Button>
            )}
          </>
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
  if (!lines.length) return <p className="mut">仅调整了空行</p>;
  return (
    <div className="lns">
      {(all ? lines : lines.slice(0, LINES)).map(({ key, kind, text }) => {
        const words = text.replace(/^#+ +/, "");
        return (
          <p key={key} className={kind}>
            {kind === "cut" ? <del>{words}</del> : kind === "ins" ? <ins>{words}</ins> : words}
          </p>
        );
      })}
      {lines.length > LINES ? (
        <button type="button" className="tx" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "收起" : `展开全部 ${lines.length} 行`}
        </button>
      ) : null}
    </div>
  );
}
