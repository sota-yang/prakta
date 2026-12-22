import type { ReactNode } from "react";
import { IconChev } from "../icons";
import { StateGlyph } from "./StateGlyph";

/**
 * One row standing for a reply's process ("工作了 39 秒 · 6 步"); open, it
 * shows the original entries. Live, the row is a spinner and the latest step.
 * The summary carries `.lm` so it lines up with the entries it folds, which
 * bring their own `.lm`.
 */
export function TurnFold({
  foldKey,
  live,
  summary,
  now,
  open,
  onToggle,
  children,
}: {
  foldKey: string;
  live: boolean;
  summary: string;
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
      <summary className="lm">
        {live ? (
          <>
            <StateGlyph state="run" />
            <span className="livenow">{now || "思考中…"}</span>
          </>
        ) : (
          <>
            <IconChev className="cv" strokeWidth={2} />
            {summary}
          </>
        )}
      </summary>
      {children}
    </details>
  );
}
