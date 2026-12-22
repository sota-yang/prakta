import { Fragment, useEffect, useRef, useState } from "react";
import { Icon } from "../icons";
import type { ToolCall } from "../api/types";
import { StateGlyph } from "./StateGlyph";
import { StepLine } from "./ToolStep";

/**
 * Collapsible work block (`.wk details`). Open/closed state is remembered per
 * block key (`sid:index`) by the parent's disclosure sets: live blocks
 * default open unless closed, finished blocks default closed unless opened.
 * New steps get the `rise` animation class.
 */
export function WorkBlock({
  blockKey,
  live,
  duration,
  steps,
  thoughts,
  now,
  open,
  onToggle,
  newStepIndex,
  source,
}: {
  blockKey: string;
  live?: boolean;
  duration?: string;
  steps: ToolCall[];
  /** Reasoning folded between steps: each appears after step `after`. */
  thoughts?: { after: number; text: string }[];
  now?: string;
  /** Controlled open state from the remembered-set helper. */
  open: boolean;
  onToggle: (next: boolean) => void;
  /** Index of a step that just arrived (for the rise animation). */
  newStepIndex?: number;
  /** The tool entry the steps are from, to fetch a cut step whole. */
  source?: { sessionId: string; seq: number };
}) {
  const ref = useRef<HTMLDetailsElement | null>(null);
  const failed = steps.filter((s) => s.status === "error").length;
  const prevCount = useRef(steps.length);
  const [animatedIndex, setAnimatedIndex] = useState<number | undefined>(undefined);

  useEffect(() => {
    if (steps.length > prevCount.current) {
      setAnimatedIndex(steps.length - 1);
      const t = window.setTimeout(() => setAnimatedIndex(undefined), 260);
      prevCount.current = steps.length;
      return () => window.clearTimeout(t);
    }
    prevCount.current = steps.length;
  }, [steps.length]);

  return (
    <details
      ref={ref}
      className="wk"
      data-wk={blockKey}
      data-live={live ? "1" : undefined}
      open={open}
      onToggle={(e) => onToggle((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary>
        {live ? (
          <>
            <StateGlyph state="run" />
            <span className="livenow">{now ?? ""}</span>
          </>
        ) : (
          <>
            <svg
              className="cv"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="m9 6 6 6-6 6" />
            </svg>
            用时 {duration ?? ""} · {steps.length} 步
            {failed ? <span className="wkerr"> · {failed} 步失败</span> : null}
          </>
        )}
      </summary>
      <div className="steps" data-steps={live ? blockKey.split(":")[0] : undefined}>
        {(thoughts ?? []).filter((t) => t.after <= 0).map((t, i) => (
          <ThoughtNote key={`t0-${i}`} text={t.text} />
        ))}
        {steps.map((s, i) => (
          <Fragment key={i}>
            <div className={i === animatedIndex || i === newStepIndex ? "stp new" : undefined}>
              <StepLine step={s} source={source ? { ...source, index: i } : undefined} />
            </div>
            {(thoughts ?? [])
              .filter((t) => t.after === i + 1)
              .map((t, j) => (
                <ThoughtNote key={`t${i + 1}-${j}`} text={t.text} />
              ))}
          </Fragment>
        ))}
        {(thoughts ?? []).filter((t) => t.after > steps.length).map((t, i) => (
          <ThoughtNote key={`te-${i}`} text={t.text} />
        ))}
      </div>
    </details>
  );
}

function ThoughtNote({ text }: { text: string }) {
  return (
    <details className="thought-fold">
      <summary>思考</summary>
      <div className="thought">{text}</div>
    </details>
  );
}

/** Static chevron used by a couple of call sites. */
export function Chevron({ name = "chev" }: { name?: "chev" }) {
  return <Icon name={name} />;
}
