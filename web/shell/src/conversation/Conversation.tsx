import { useMemo, type ReactNode } from "react";
import { useLiveTopics } from "../api/LiveProvider";
import { useLiveTail, useOpenAsks, useSendMessage, useSession, useSessionEntries, useStopSession } from "../api/queries";
import type { Ask, Session } from "../api/types";
import { AskCard } from "../asks/AskCard";
import { useAnswer } from "../asks/useAnswer";
import { useShell } from "../frame/shell";
import { useScrollPin } from "../hooks/useScrollPin";
import { Icon } from "../icons";
import { cx } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { ActorMark } from "../ui/marks";
import { Composer, type Shown } from "./Composer";
import { splitChanges } from "./changeNotes";
import { EarlierEntries } from "./EarlierEntries";
import { Thread, type OpenBeside, type Placed } from "./Thread";
import { stretches } from "./timelineModel";
import { useReadOnScreen } from "./useReadOnScreen";
import { nowText } from "./workSteps";

interface ConversationProps {
  sessionId: string;
  open: OpenBeside;
  /** What the box to type in says. */
  label: string;
  /** Left in the box, before the model: who is spoken to. */
  left?: ReactNode;
  model?: ReactNode;
  /** Where what is typed waits; the conversation itself unless given. */
  draft?: string;
  autoFocus?: boolean;
  /** Beside a page instead of in the middle of it. */
  beside?: boolean;
  /** The task whose open questions show here, whoever asks. */
  taskId?: string;
  /** Its questions show beside instead. */
  askedBeside?: string;
  /** Shown while nothing was said yet. */
  empty?: ReactNode;
  /** Before what was said. */
  top?: ReactNode;
  /** Instead of the box. */
  foot?: ReactNode;
  onSend?: (text: string, shown: Shown) => Promise<unknown>;
  /** What came of it, shown where it happened. */
  placed?: readonly Placed[];
}

/** Why nothing can be said in a conversation; null when it can. */
function closedWhy(session: Session | undefined): string | null {
  if (session?.own_terminal) return "正在终端中运行，此处只读";
  if (session?.workspace_gone) return "工作目录已删除，此处只读";
  return null;
}

/** Stops a conversation's work, asking first when a question would go with it. */
export function useStop(): (session: Session) => Promise<void> {
  const shell = useShell();
  const stop = useStopSession().mutateAsync;
  return async (session) => {
    if (session.status === "waiting" && session.open_asks?.length) {
      const sure = await shell.ask({ title: "停止运行？", note: "待确认的问题将一并取消。", confirm: "停止", danger: true });
      if (!sure) return;
    }
    try {
      await stop(session.id);
    } catch (error) {
      shell.failed(error, "停止失败，请重试");
    }
  };
}

/** One conversation: what was said, the question it waits on, and the box to type in. */
export function Conversation({
  sessionId,
  open,
  label,
  left,
  model,
  draft = sessionId,
  autoFocus,
  beside,
  taskId,
  askedBeside,
  empty,
  top,
  foot,
  onSend,
  placed,
}: ConversationProps) {
  useLiveTopics([`session:${sessionId}`]);
  const session = useSession(sessionId).data;
  const entries = useSessionEntries(sessionId).data;
  const tail = useLiveTail(sessionId);
  const asks = useOpenAsks().data?.items;
  const send = useSendMessage().mutateAsync;
  const stop = useStop();
  const { give } = useAnswer();
  useReadOnScreen(session);
  const running = session?.status === "running";
  const last = entries?.[entries.length - 1];
  // A page of entries can bring the finished reply before the frame that ends its stream.
  const landed = !!tail?.said && last?.speaker.kind !== "owner" && !!last?.text?.startsWith(tail.said.trimEnd());
  const said = landed ? "" : tail?.said;
  const { ref, measure } = useScrollPin(`${last?.id}:${last?.text?.length ?? 0}:${last?.tools?.length ?? 0}:${said?.length ?? 0}:${running}`);

  const mine = (asks ?? []).filter(
    (a) =>
      a.session_id !== askedBeside &&
      (a.session_id === sessionId || a.also_shown_in?.includes(sessionId) || (!!taskId && a.thing_id === taskId)),
  );
  const ask = mine[0];
  const closed = closedWhy(session);
  // Work at the end that is still going on says itself what it is at.
  const told = useMemo(() => !!entries && stretches(entries, { running }).at(-1)?.end === entries.length, [entries, running]);

  const say = async (text: string, shown: Shown) => {
    if (ask?.allow_text) await give(ask, { text });
    else if (onSend) await onSend(text, shown);
    else await send({ sessionId, text });
  };

  const dock = (
    <>
      {ask ? <AskCard key={ask.id} ask={ask} from={<AskedBy ask={ask} sessionId={sessionId} open={open} />} say={closed ? "field" : "below"} /> : null}
      {foot ??
        (closed ? (
          <p className="work">
            <Icon name="eye" />
            {closed}
          </p>
        ) : (
          <Composer
            draft={draft}
            autoFocus={autoFocus}
            label={ask?.allow_text ? "输入回复" : running ? "输入补充说明" : label}
            onSend={say}
            onStop={running && session ? () => void stop(session) : undefined}
            left={left}
            model={model}
            botId={session?.agent_id ?? undefined}
            sessionId={sessionId}
            picturesFor={ask?.allow_text ? ask.session_id : sessionId}
            files={session?.project_id && session.branch ? { projectId: session.project_id, branch: session.branch } : null}
          />
        ))}
    </>
  );

  return (
    <>
      <div className={beside ? "pb chat" : "thread"} data-thread ref={ref} onScroll={measure}>
        <div className="col" role="log" aria-label="对话">
          {top}
          <EarlierEntries sessionId={sessionId} oldestId={entries?.[0]?.id} />
          {session && entries ? <Thread session={session} entries={entries} open={open} taskId={taskId} placed={placed} /> : null}
          {said ? (
            <div className="say">
              <Markdown text={splitChanges(said).text} streaming />
              <span className="cur" />
            </div>
          ) : running && session && !told ? (
            <div className="work live" role="status">
              <ActorMark actor={session.actor} />
              <span className="shim">{nowText(session.now) || "思考中"}</span>
            </div>
          ) : null}
          {entries && !entries.length && !running ? empty : null}
        </div>
      </div>
      <div className={cx(beside ? "pdock" : "dock")}>{beside ? dock : <div className="col">{dock}</div>}</div>
    </>
  );
}

/** Whose question it is, when it is not the one spoken to here. */
function AskedBy({ ask, sessionId, open }: { ask: Ask; sessionId: string; open: OpenBeside }) {
  const who = ask.chain?.[ask.chain.length - 1];
  if (ask.session_id === sessionId || !who) return null;
  return (
    <button type="button" className="f" onClick={() => open.worker(ask.session_id)}>
      <ActorMark actor={who} />
      <span className="el">{who.name} 的问题，查看对话</span>
    </button>
  );
}
