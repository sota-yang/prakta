import type { ReactNode } from "react";
import type { DiffFile } from "../api/types";

/** One line of a diff, by its number on the side it exists on. */
export interface DiffLineRef {
  path: string;
  line: number;
  side: "new" | "old";
  text: string;
}

export const sameLine = (a: Omit<DiffLineRef, "text">, b: Omit<DiffLineRef, "text">) =>
  a.path === b.path && a.line === b.line && a.side === b.side;

const CLASS = { hunk: "h", add: "a", remove: "d", context: "" } as const;
const SIGN = { add: "+", remove: "−", context: "" } as const;

/** Every line with its number: the server's, else counted from the hunk headers. */
export function numberedLines(file: DiffFile): Array<{ kind: DiffFile["hunks"][number]["type"]; text: string; ref: DiffLineRef | null }> {
  let oldNo = 1;
  let newNo = 1;
  return file.hunks.map((l) => {
    if (l.type === "hunk") {
      const m = /@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l.text);
      if (m) {
        oldNo = Number(m[1]);
        newNo = Number(m[2]);
      }
      return { kind: l.type, text: l.text, ref: null };
    }
    const oldLine = l.old_line ?? (l.type !== "add" ? oldNo : null);
    const newLine = l.new_line ?? (l.type !== "remove" ? newNo : null);
    if (oldLine != null) oldNo = oldLine + 1;
    if (newLine != null) newNo = newLine + 1;
    const line = (newLine ?? oldLine)!;
    return { kind: l.type, text: l.text, ref: { path: file.path, line, side: newLine != null ? "new" : "old", text: l.text } };
  });
}

/** `@@ -84,3 +90,3 @@ async def forward():` as the line it starts at and what it is in. */
function hunkTitle(text: string): string {
  const m = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)$/.exec(text);
  return m ? `第 ${m[1]} 行起${m[2] ? `  ${m[2]}` : ""}` : text;
}

/**
 * A file's changed lines. With `onLine` a click on a line (or its number, for
 * the keyboard) picks it; dragging to select text does not.
 */
export function DiffLines({
  file,
  onLine,
  under,
}: {
  file: DiffFile;
  onLine?: (ref: DiffLineRef) => void;
  /** What sits under a line: comments and the one being written. */
  under?: (ref: DiffLineRef) => ReactNode;
}) {
  return (
    <div className="difflines">
      {numberedLines(file).map(({ kind, text, ref }, i) => {
        if (!ref) {
          return (
            <div key={i} className="ln h">
              {hunkTitle(text)}
            </div>
          );
        }
        const body = /^[ +-]/.test(text) ? text.slice(1) : text;
        return (
          <div key={i}>
            <div
              className={`ln ${CLASS[kind]}${onLine ? " pickable" : ""}`}
              onClick={onLine ? () => !window.getSelection()?.toString() && onLine(ref) : undefined}
            >
              {onLine ? (
                <button type="button" className="no" aria-label={`给 ${ref.path} 第 ${ref.line} 行留意见`} title="留意见">
                  {ref.line}
                </button>
              ) : (
                <span className="no">{ref.line}</span>
              )}
              <span className="g">{kind === "hunk" ? "" : SIGN[kind]}</span>
              <span className="tx">{body || " "}</span>
            </div>
            {under?.(ref)}
          </div>
        );
      })}
    </div>
  );
}
