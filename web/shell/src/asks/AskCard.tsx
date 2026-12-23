import { useRef, type ReactNode } from "react";
import { answerText, type Ask } from "../api/types";
import { Icon } from "../icons";
import { questionLine } from "../tasks/progress";
import { cx } from "../ui/controls";
import { AskBody } from "./AskBody";
import { useAnswer } from "./useAnswer";

/** One question where it was asked. What is typed in the box under it answers it too. */
export function AskCard({ ask, from, slim, say = "below" }: { ask: Ask; from?: ReactNode; slim?: boolean; say?: "field" | "below" }) {
  const card = useRef<HTMLElement>(null);
  const { give, pending } = useAnswer();
  return (
    <article ref={card} className={cx("need", slim && "slim")} aria-label={`等你定：${questionLine(ask.question)}`}>
      {from}
      <b>{questionLine(ask.question)}</b>
      <AskBody ask={ask} busy={pending} say={say} onAnswer={(how, draft) => void give(ask, how, { card: card.current, draft })} />
    </article>
  );
}

/** What was asked and what was said, once it is over. */
export function AnsweredAsk({ ask }: { ask: Ask }) {
  return (
    <div className="work told">
      <Icon name="tick" />
      <span>
        {questionLine(ask.question)}
        <b>{ask.state === "answered" ? answerText(ask) : "不用答了"}</b>
      </span>
    </div>
  );
}
