import type { ReactNode } from "react";
import { IconChev } from "../icons";
import { StateGlyph } from "./StateGlyph";

/**
 * One line standing for a stretch of work ("改了 2 个文件、运行 3 条命令 · 39 秒");
 * open, it shows the steps. Live, the line is a spinner and the current step.
 */
export function TurnFold({
  foldKey,
  live,
  summary,
  span,
  now,
  open,
  onToggle,
  children,
}: {
  foldKey: string;
  live: boolean;
  summary: string;
  /** How long it took. */
  span: string;
  now: string;
  open: boolean;
  onToggle: (next: boolean) => void;
  children: ReactNode;
}) {
  return (
    <details
      className="turn-fold"
      data-turn={foldKey}
      data-live={live ? "1" : undefined}
      open={open}
      onToggle={(e) => onToggle(e.currentTarget.open)}
    >
      <summary>
        {live ? (
          <>
            <StateGlyph state="run" />
            <span className="livenow el">{now || "思考中…"}</span>
          </>
        ) : (
          <>
            <IconChev className="cv" strokeWidth={2} />
            <span className="el">{summary || "思考"}</span>
            <span className="span">{span}</span>
          </>
        )}
      </summary>
      {open ? children : null}
    </details>
  );
}
