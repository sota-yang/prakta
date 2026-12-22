import { Icon } from "../icons";
import { clock, type ActorRef, type Ask, type Glyph, type SessionStatus } from "../api/types";
import { Aic } from "./Avatar";
import { AskCard, questionLine, type AnswerFn } from "./AskCard";
import { Markdown } from "./Markdown";
import { StateGlyph } from "./StateGlyph";
import { Button, GhostButton } from "./controls";

/** Five stat tiles (`.figs`). */
export function StatTiles({
  waiting,
  running,
  doneToday,
  conversations,
  tokensWan,
  onJump,
  onUsage,
}: {
  waiting: number;
  running: number;
  doneToday: number;
  conversations: number;
  tokensWan: number;
  onJump?: (id: string) => void;
  onUsage?: () => void;
}) {
  const fig = (
    n: React.ReactNode,
    label: React.ReactNode,
    onClick?: () => void,
    ariaLabel?: string,
  ) => (
    <button type="button" className="fig" onClick={onClick} aria-label={ariaLabel}>
      <b>{n}</b>
      <span>{label}</span>
    </button>
  );
  return (
    <div className="figs">
      {fig(
        waiting,
        waiting ? <><StateGlyph state="wait" />待处理</> : "待处理",
        () => onJump?.("wait"),
        `${waiting} 个待处理`,
      )}
      {fig(running, running ? <><StateGlyph state="run" />进行中</> : "进行中", () => onJump?.("run"))}
      {fig(doneToday, "今天完成", () => onJump?.("done"))}
      {fig(conversations, "今天对话", () => onJump?.("conv"))}
      {fig(
        <>{tokensWan}<i>万</i></>,
        "今天 token",
        onUsage,
      )}
    </div>
  );
}

/** Participant chain in the overview ask top row (`.chain`). */
export function Chain({ actors }: { actors: Array<{ actor?: ActorRef; label: string }> }) {
  return (
    <span className="chain">
      {actors.map((a, i) => (
        <span key={i}>
          {i ? (
            <i>
              <Icon name="chev" />
            </i>
          ) : null}
          {a.actor ? <Aic actor={a.actor} size="sm" /> : null}
          {a.label}
        </span>
      ))}
    </span>
  );
}

/** Overview ask item (`.item` with focus bar). */
export function AskItem({
  ask,
  index,
  focused,
  keys,
  chain,
  source,
  onFocus,
  onOpen,
  onAnswer,
  onExtra,
  onDraft,
}: {
  ask: Ask;
  index: number;
  focused?: boolean;
  keys?: boolean;
  chain?: React.ReactNode;
  source?: React.ReactNode;
  onFocus?: () => void;
  onOpen?: () => void;
  onAnswer?: AnswerFn;
  onExtra?: (ask: Ask, index: number) => void;
  onDraft?: (id: string, draft: string) => void;
}) {
  return (
    <div
      className={`item${focused ? " focus" : ""}`}
      data-item={index}
      onClick={onFocus}
    >
      <div className="top">
        <span className="ttl" role="button" tabIndex={0} onClick={(e) => { e.stopPropagation(); onOpen?.(); }}
          onKeyDown={(e) => e.key === "Enter" && onOpen?.()}>
          {ask.title || questionLine(ask.question)}
        </span>
        {chain ?? source}
        <span className="sp" />
        <span>{clock(ask.created_at)}</span>
      </div>
      {ask.title || ask.question.trim().includes("\n") ? (
        <div className="q2">
          <Markdown text={ask.question} />
        </div>
      ) : null}
      <AskCard ask={ask} mode="overview" keys={keys} onAnswer={onAnswer} onExtra={onExtra} onDraft={onDraft} />
    </div>
  );
}

/** Answered-this-visit row (`.item.gone`). */
export function GoneRow({ title, answer }: { title: string; answer: string }) {
  return (
    <div className="item gone">
      <Icon name="tick" />
      <span>{title}</span>
      <b>{answer}</b>
    </div>
  );
}

/** Run/done list row (`.lrow`). */
export function ListRow({
  state,
  title,
  who,
  where,
  now,
  time,
  onClick,
  done,
}: {
  state: SessionStatus | Glyph;
  title: React.ReactNode;
  who?: React.ReactNode;
  where?: React.ReactNode;
  now?: React.ReactNode;
  time?: string;
  onClick?: () => void;
  done?: boolean;
}) {
  const inner = (
    <>
      <StateGlyph state={done ? "done" : state} />
      <span className="ti">{title}</span>
      <span className="w">
        {who}
        {where}
      </span>
      <span className="nw">{now}</span>
      <span className="t">{time}</span>
    </>
  );
  return onClick ? (
    <button type="button" className="lrow" onClick={onClick}>
      {inner}
    </button>
  ) : (
    <div className="lrow static">{inner}</div>
  );
}

/** Card shell (`.card`). */
export function Card({
  id,
  title,
  count,
  by,
  onBy,
  more,
  children,
}: {
  id?: string;
  title: React.ReactNode;
  count?: React.ReactNode;
  by?: string;
  onBy?: () => void;
  more?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="card" id={id}>
      <h3>
        {title}
        {count != null && count !== "" ? <span className="n">{count}</span> : null}
        <span className="sp" />
        {by ? (
          <button type="button" className="by" onClick={onBy}>
            {by}
          </button>
        ) : null}
        {more}
      </h3>
      {children}
    </section>
  );
}

/** Card row (`.crow`), button when clickable. */
export function Crow({
  title,
  sub,
  right,
  actor,
  onClick,
}: {
  title: React.ReactNode;
  sub?: React.ReactNode;
  right?: React.ReactNode;
  actor?: ActorRef;
  onClick?: () => void;
}) {
  const inner = (
    <>
      {actor ? <Aic actor={actor} size="sm" /> : null}
      <span className="t">
        {title}
        {sub ? <span className="sub">{sub}</span> : null}
      </span>
      {right ? <span className="r">{right}</span> : null}
    </>
  );
  return onClick ? (
    <button type="button" className="crow" onClick={onClick}>
      {inner}
    </button>
  ) : (
    <div className="crow">{inner}</div>
  );
}

/** Ranked usage bar row (`.mrow`). */
export function MRow({
  name,
  value,
  max,
  sub,
  onClick,
}: {
  name: React.ReactNode;
  value: number;
  max: number;
  sub?: string;
  onClick?: () => void;
}) {
  const width = Math.max(1.5, (value / max) * 100);
  const inner = (
    <>
      <span className="nm">
        {name}
        {sub ? <span className="sub">{sub}</span> : null}
      </span>
      <span className="v">{value} 万</span>
      <span className="tr">
        <i style={{ width: `${width}%` }} />
      </span>
    </>
  );
  return onClick ? (
    <button type="button" className="mrow" title={`${value} 万`} onClick={onClick}>
      {inner}
    </button>
  ) : (
    <div className="mrow" title={`${value} 万`}>
      {inner}
    </div>
  );
}

export function AddCardButton({ label, onClick }: { label: string; onClick?: () => void }) {
  return (
    <button type="button" className="card add" onClick={onClick}>
      <Icon name="plus" />
      {label}
    </button>
  );
}

export function SectionHeader({
  id,
  title,
  count,
  action,
}: {
  id?: string;
  title: string;
  count?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="fh" id={id}>
      {title}
      {count != null && count !== "" ? <span className="n">{count}</span> : null}
      <span className="sp" />
      {action}
    </div>
  );
}

export function MoreButton({ label, onClick }: { label: string; onClick?: () => void }) {
  return (
    <GhostButton style={{ margin: "6px 0 0 -8px" }} onClick={onClick}>
      {label}
    </GhostButton>
  );
}

export function AllClear({ children }: { children: React.ReactNode }) {
  return <div className="allclear">{children}</div>;
}

// Re-export Button for convenience in gallery.
export { Button };
