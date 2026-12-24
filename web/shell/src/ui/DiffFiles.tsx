import { useState, type ReactNode } from "react";
import { Icon } from "../icons";
import { cx } from "./controls";
import type { DiffLine, FileChanges } from "./diff";

/** A line of a change, to point a comment at. */
export interface LineRef {
  path: string;
  line: number;
  side: "new" | "old";
  text: string;
}

const SIGN = { add: "+", remove: "−", context: "", hunk: "" } as const;

function ChangeCount({ added, removed }: { added: number; removed: number }) {
  if (!added && !removed) return null;
  return (
    <span className="mono">
      {added ? <span className="add">+{added}</span> : null}
      {removed ? <span className="del"> −{removed}</span> : null}
    </span>
  );
}

/** Changed files, one foldable row each with why it changed. */
export function DiffFiles({
  files,
  notes,
  onLine,
  under,
  right,
}: {
  files: readonly FileChanges[];
  /** What each file's change was for. */
  notes?: ReadonlyMap<string, string>;
  /** A line was clicked (or its number, from the keyboard); selecting text is no click. */
  onLine?: (ref: LineRef, at: HTMLElement) => void;
  /** What stands under a line. */
  under?: (ref: LineRef) => ReactNode;
  /** More about a file, beside its count. */
  right?: (file: FileChanges) => ReactNode;
}) {
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set(files.length === 1 ? [files[0]!.path] : []));
  const toggle = (path: string) => {
    const next = new Set(open);
    if (!next.delete(path)) next.add(path);
    setOpen(next);
  };
  return files.map((f) => {
    const on = open.has(f.path);
    const why = notes?.get(f.path);
    return (
      <section key={f.path} className="df">
        <div className="dfh">
          <button type="button" aria-expanded={on} onClick={() => toggle(f.path)}>
            <Icon name="chev" />
            <span className="x">
              {why ? <span>{why}</span> : null}
              <small className="mono">{f.path}</small>
            </span>
            <ChangeCount added={f.added} removed={f.removed} />
          </button>
          {right?.(f)}
        </div>
        {on ? (
          <div className="dl">
            {f.lines.map((l, i) => (
              <Line key={i} path={f.path} line={l} onLine={onLine} under={under} />
            ))}
            {f.lines.length ? null : <p className="hint">这个文件没有能按行看的内容</p>}
          </div>
        ) : null}
      </section>
    );
  });
}

function Line({
  path,
  line,
  onLine,
  under,
}: {
  path: string;
  line: DiffLine;
  onLine?: (ref: LineRef, at: HTMLElement) => void;
  under?: (ref: LineRef) => ReactNode;
}) {
  if (line.line === undefined || !line.side) return <div className="ln h">{line.text}</div>;
  const ref: LineRef = { path, line: line.line, side: line.side, text: line.text };
  const pick = onLine ? (at: HTMLElement) => !window.getSelection()?.toString() && onLine(ref, at) : undefined;
  return (
    <div>
      <div className={cx("ln", line.kind, pick && "point")} onClick={pick && ((e) => pick(e.currentTarget))}>
        {onLine ? (
          <button type="button" className="no" aria-label={`给 ${path} 第 ${line.line} 行写意见`}>
            {line.line}
          </button>
        ) : (
          <span className="no">{line.line}</span>
        )}
        <span className="g">{SIGN[line.kind]}</span>
        <span>{line.text || " "}</span>
      </div>
      {under?.(ref)}
    </div>
  );
}
