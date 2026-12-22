import { useEffect, useRef, useState } from "react";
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

/**
 * The ask block in its three shapes (prototype `askInner`/`askBlock`,
 * L1676-1691): full card with facts/quote/draft/options/else input,
 * `mini` one-line options, and `done` dashed answer.
 */
export function AskCard({
  ask,
  mode = "conv",
  keys = false,
  onAnswer,
  onExtra,
  onOpenSession,
  onDraft,
}: {
  ask: Ask;
  mode?: "conv" | "mini" | "overview";
  keys?: boolean;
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
      <div className="ask done">
        <Icon name="tick" />
        <span>{questionLine(ask.question)}</span>
        <b>{answerText(ask)}</b>
      </div>
    );
  }

  const extras = ask.extra_actions ?? [];

  if (mode === "mini") {
    return (
      <div className="ask mini">
        <div className="q">
          <Markdown text={ask.question} />
        </div>
        <div className="in2">
          <div className="opts">
            {ask.options.map((o, j) => (
              <Button key={j} variant={j === 0 ? "pri" : "default"} {...option(j)}>
                {o.label}
              </Button>
            ))}
            {extras.map((m, j) =>
              m.open_pane?.session_id ? (
                <Button key={`x${j}`} variant="quiet" onClick={() => onExtra?.(ask, j)}>
                  {m.label}
                </Button>
              ) : null,
            )}
            <Button variant="quiet" onClick={() => onOpenSession?.(ask.session_id)}>
              去那个对话
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const inner = (
    <>
      {ask.quote ? (
        <div className="quote">
          <b>{ask.quote.from}</b>
          <span>{ask.quote.text}</span>
        </div>
      ) : null}
      {ask.draft != null ? (
        <div
          ref={draftRef}
          className="draft"
          contentEditable
          suppressContentEditableWarning
          spellCheck={false}
          data-draft={ask.id}
          onInput={(e) => saveDraft(ask.id, (e.target as HTMLDivElement).innerText.trim())}
          onBlur={flushDraft}
        />
      ) : null}
      {ask.facts && ask.facts.length ? (
        <dl className="facts">
          {ask.facts.map((f, i) => (
            <Fact key={i} k={f.label} v={f.text} />
          ))}
        </dl>
      ) : null}
      <div className="opts">
        {ask.options.map((o, j) => (
          <Button key={j} variant={j === 0 ? "pri" : "default"} hint={keys ? String(j + 1) : undefined} {...option(j)}>
            {o.label}
          </Button>
        ))}
        {extras.map((m, j) =>
          m.open_pane?.session_id || m.open_doc ? (
            <Button key={`x${j}`} variant="quiet" onClick={() => onExtra?.(ask, j)}>
              {m.label}
            </Button>
          ) : null,
        )}
        {ask.allow_text ? (
          <input
            className="else"
            data-else={ask.id}
            placeholder="其他回答…"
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
      </div>
    </>
  );

  // On the overview the item carries the question; the ask's body sits in it directly.
  if (mode === "overview") return inner;

  return (
    <div className="ask">
      <div className="q">
        <Markdown text={ask.question} />
      </div>
      <div className="in2">{inner}</div>
    </div>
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
