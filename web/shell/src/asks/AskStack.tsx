import { useRef, useState } from "react";
import { useAgents } from "../api/queries";
import type { Ask } from "../api/types";
import { go, path } from "../frame/route";
import { Icon } from "../icons";
import { isLong, questionLine } from "../tasks/progress";
import { cx, Button } from "../ui/controls";
import { AskBody } from "./AskBody";
import { useAnswer, type Answer } from "./useAnswer";

/** All open questions in one stack: one is unfolded, the others are a line each. */
export function AskStack({ asks }: { asks: readonly Ask[] }) {
  const [picked, setPicked] = useState<string | null>(null);
  const on = asks.some((a) => a.id === picked) ? picked : asks[0]?.id;
  return (
    <div className="decs">
      {asks.map((ask) => (
        <StackedAsk key={ask.id} ask={ask} on={ask.id === on} onOpen={() => setPicked(ask.id)} />
      ))}
    </div>
  );
}

function StackedAsk({ ask, on, onOpen }: { ask: Ask; on: boolean; onOpen: () => void }) {
  const card = useRef<HTMLElement>(null);
  const { choose, pending } = useAnswer();
  const bots = useAgents().data?.items;
  const bot = ask.chain?.find((a) => a.kind === "agent")?.id;
  const from = ask.title || bots?.find((b) => b.id === bot)?.name;
  const line = questionLine(ask.question);
  const answer = (how: Answer, draft?: string) => choose(ask, how, { card: card.current, draft });
  return (
    <article ref={card} className={cx("dec", on && "on")} data-row={ask.id} aria-label={`待确认：${line}`}>
      <button type="button" className="dh" aria-expanded={on} onClick={onOpen}>
        <span className="dot wait" />
        <span className={cx("x", on ? isLong(ask.question) && "long" : "el")}>{line}</span>
        {from ? <span className="mut el">{from}</span> : null}
        <Icon name="down" />
      </button>
      <div className="db">
        <div>
          <AskBody ask={ask} busy={pending} onAnswer={answer}>
            <Button kind="quiet" onClick={() => go(path("c", ask.session_id))}>
              查看对话
            </Button>
          </AskBody>
        </div>
      </div>
    </article>
  );
}
