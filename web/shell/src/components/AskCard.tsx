import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon } from "../icons";
import { answerText, type Ask } from "../api/types";
import { Button } from "./controls";
import { Markdown } from "./Markdown";

/** Answers an ask; a returned promise holds the card pending until it settles. */
export type AnswerFn = (askId: string, index: number, text?: string) => void | Promise<unknown>;

/** A question's first line without Markdown marks, for one-line places. */
export function questionLine(question: string): string {
  const line = question.split("\n").find((l) => l.trim()) ?? "";
  return line
    .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "")
    .replace(/(\*\*|__|`)(.+?)\1/g, "$2")
    .trim();
}

/** Which answer is on its way: an option's index, `-1` for typed text. */
function usePending(onAnswer: AnswerFn | undefined) {
  const [pending, setPending] = useState<number | null>(null);
  const answer = (askId: string, index: number, text: string | undefined, done?: () => void) => {
    if (pending !== null || !onAnswer) return;
    const result = text === undefined ? onAnswer(askId, index) : onAnswer(askId, index, text);
    if (!result || typeof (result as Promise<unknown>).then !== "function") {
      done?.();
      return;
    }
    setPending(index);
    void (result as Promise<unknown>).then(
      () => {
        setPending(null);
        done?.();
      },
      () => setPending(null),
    );
  };
  return { pending, answer };
}

/** Debounced draft persistence: the parent PATCHes the ask on edits. */
function useDraftSave(onDraft: ((askId: string, draft: string) => void) | undefined) {
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef<{ id: string; text: string } | null>(null);
  const onDraftRef = useRef(onDraft);
  useEffect(() => {
    onDraftRef.current = onDraft;
  }, [onDraft]);
  const flush = () => {
    window.clearTimeout(timer.current);
    if (latest.current) {
      const { id, text } = latest.current;
      latest.current = null;
      onDraftRef.current?.(id, text);
    }
  };
  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      // Flush on unmount so the last keystrokes are not lost.
      if (latest.current) onDraftRef.current?.(latest.current.id, latest.current.text);
    },
    [],
  );
  const schedule = (id: string, text: string) => {
    latest.current = { id, text };
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, 500);
  };
  return { schedule, flush };
}

/** A question as its first line and the rest of what it says. */
function splitQuestion(question: string): { title: string; rest: string } {
  const lines = question.split("\n");
  const at = lines.findIndex((l) => l.trim());
  return { title: questionLine(question), rest: lines.slice(at + 1).join("\n").trim() };
}

/**
 * An open question to answer in place. `dock` sits above a conversation's
 * composer, `card` stands on home, `mini` shows another conversation's
 * question inside this one.
 */
export function AskCard({
  ask,
  mode = "dock",
  from,
  waiting = 0,
  typeBelow = false,
  onAnswer,
  onExtra,
  onOpenSession,
  onDraft,
}: {
  ask: Ask;
  mode?: "dock" | "card" | "mini";
  /** Who asks and when, above a card. */
  from?: ReactNode;
  /** More questions queued behind this one. */
  waiting?: number;
  /** What is typed in the composer under it answers it, so it needs no field of its own. */
  typeBelow?: boolean;
  onAnswer?: AnswerFn;
  onExtra?: (ask: Ask, index: number) => void;
  onOpenSession?: (sessionId: string) => void;
  onDraft?: (askId: string, draft: string) => void;
}) {
  const draftRef = useRef<HTMLDivElement | null>(null);
  const { schedule: saveDraft, flush: flushDraft } = useDraftSave(onDraft);
  const { pending, answer } = usePending(onAnswer);
  const option = (j: number) => ({
    disabled: pending !== null,
    "aria-busy": pending === j || undefined,
    className: pending === j ? "busy" : undefined,
    onClick: () => answer(ask.id, j, undefined),
  });

  // Keep the contenteditable's text stable across parent re-renders; uncontrolled.
  // While focused the user owns the DOM: a PATCH echo must not reset the caret.
  useEffect(() => {
    const el = draftRef.current;
    if (!el || document.activeElement === el) return;
    const current = el.innerText ?? el.textContent ?? "";
    if (current.trim() !== (ask.draft ?? "").trim()) {
      el.innerText = ask.draft ?? "";
    }
  }, [ask.draft]);

  if (ask.state !== "open") {
    return (
      <div className="answered">
        <small>{questionLine(ask.question)}</small>
        <span>
          <Icon name="tick" />
          {answerText(ask)}
        </span>
      </div>
    );
  }

  const { title, rest } = splitQuestion(ask.question);
  const details =
    mode === "mini" ? null : (
      <>
        {ask.quote ? (
          <div className="quote">
            <b>{ask.quote.from}</b>
            <span>{ask.quote.text}</span>
          </div>
        ) : null}
        {ask.facts?.length ? (
          <dl className="facts">
            {ask.facts.map((f, i) => (
              <Fact key={i} k={f.label} v={f.text} />
            ))}
          </dl>
        ) : null}
      </>
    );

  return (
    <section className={`ask ${mode}`} aria-label={`需要你决定：${title}`}>
      {from ? <div className="askfrom">{from}</div> : null}
      <h2>
        {mode === "card" ? null : <span className="st wait" aria-hidden="true" />}
        <span>{title}</span>
      </h2>
      <div className="askbody">
        {rest ? <Markdown text={rest} /> : null}
        {details}
      </div>
      {ask.draft != null && mode !== "mini" ? (
        <div
          ref={draftRef}
          className="draft"
          contentEditable
          suppressContentEditableWarning
          spellCheck={false}
          role="textbox"
          aria-multiline="true"
          aria-label="回复内容，可以直接改"
          data-draft={ask.id}
          onInput={(e) => saveDraft(ask.id, (e.target as HTMLDivElement).innerText.trim())}
          onBlur={flushDraft}
        />
      ) : null}
      <div className="opts">
        {ask.options.map((o, j) => (
          <Button
            key={j}
            size={mode === "dock" ? undefined : "sm"}
            variant={j === 0 ? "pri" : "default"}
            title={o.description ?? undefined}
            {...option(j)}
          >
            {o.label}
          </Button>
        ))}
        {(ask.extra_actions ?? []).map((m, j) =>
          m.open_pane?.session_id || m.open_doc ? (
            <Button key={`x${j}`} size={mode === "dock" ? undefined : "sm"} variant="quiet" onClick={() => onExtra?.(ask, j)}>
              {m.label}
            </Button>
          ) : null,
        )}
        {mode !== "dock" && onOpenSession ? (
          <Button size="sm" variant="quiet" onClick={() => onOpenSession(ask.session_id)}>
            {mode === "mini" ? "去那个对话" : "看详情"}
          </Button>
        ) : null}
        {ask.allow_text && (mode === "dock" ? !typeBelow : mode === "card" && !ask.options.length) ? (
          <input
            className="else"
            data-else={ask.id}
            placeholder="其他回答…"
            aria-label="其他回答"
            autoComplete="off"
            readOnly={pending !== null}
            aria-busy={pending === -1 || undefined}
            onKeyDown={(e) => {
              const input = e.currentTarget;
              if (e.key === "Enter" && !e.nativeEvent.isComposing && input.value.trim()) {
                answer(ask.id, -1, input.value.trim(), () => {
                  input.value = "";
                });
              }
            }}
          />
        ) : null}
        {mode === "dock" && (typeBelow || waiting) ? (
          <span className="askhint">
            {[typeBelow ? "也可以在下面直接说" : "", waiting ? `后面还有 ${waiting} 个问题` : ""].filter(Boolean).join("，")}
          </span>
        ) : null}
      </div>
    </section>
  );
}

function Fact({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt>{k}</dt>
      <dd>{v}</dd>
    </>
  );
}
