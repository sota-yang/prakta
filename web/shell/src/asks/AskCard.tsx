import { useRef, type ReactNode } from "react";
import { answerText, type Ask } from "../api/types";
import { Icon } from "../icons";
import { isLong, questionLine } from "../tasks/progress";
import { cx } from "../ui/controls";
import { AskBody } from "./AskBody";
import { useAnswer } from "./useAnswer";

/** One question where it was asked. What is typed in the box under it answers it too. */
export function AskCard({ ask, from, slim, say = "below" }: { ask: Ask; from?: ReactNode; slim?: boolean; say?: "field" | "below" }) {
  const card = useRef<HTMLElement>(null);
  const { choose, pending } = useAnswer();
  return (
    <article ref={card} className={cx("need", slim && "slim")} aria-label={`待确认：${questionLine(ask.question)}`}>
      {from}
      <b className={cx(isLong(ask.question) && "long")}>{questionLine(ask.question)}</b>
      <AskBody ask={ask} busy={pending} say={say} onAnswer={(how, draft) => choose(ask, how, { card: card.current, draft })} />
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
        <b>{ask.state === "answered" ? answerText(ask) : "已取消"}</b>
      </span>
    </div>
  );
}
