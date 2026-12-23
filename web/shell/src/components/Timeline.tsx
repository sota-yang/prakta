import { Fragment, memo, useMemo } from "react";
import { Icon, type IconName } from "../icons";
import {
  answerText,
  clock,
  type ActorRef,
  type Ask,
  type ChangeStat,
  type Session,
  type SessionEntry,
  type ToolCall,
} from "../api/types";
import { Aic, Pav } from "./Avatar";
import { AskCard, questionLine, type AnswerFn } from "./AskCard";
import { splitChanges, type ChangeNote } from "./changeNotes";
import { Markdown } from "./Markdown";
import { ResultCard } from "./ResultCard";
import { StateGlyph } from "./StateGlyph";
import { StepLine } from "./ToolStep";
import { TurnFold } from "./TurnFold";
import { ThoughtNote, WorkBlock } from "./WorkBlock";
import { stepText, workSteps, workSummary } from "./workSteps";
import {
  planTimeline,
  spanLabel,
  stepsOf,
  turnFolds,
  type TimelineGroup,
  type TurnFold as TurnFoldRun,
} from "./timelineModel";

/** What an agent-to-agent chip shows about the other session. */
export interface HandoffTarget {
  where: string;
  actor?: ActorRef;
  state?: Session["status"];
  worker?: boolean;
  add?: string;
  del?: string;
}

export interface TimelineCallbacks {
  onAnswer?: AnswerFn;
  onAskExtra?: (ask: Ask, index: number) => void;
  onOpenSession?: (sessionId: string) => void;
  onSplit?: (sessionId: string) => void;
  onDraft?: (askId: string, draft: string) => void;
  /** Opens the changes of this conversation's branch, at one file when given. */
  onOpenChanges?: (path?: string) => void;
  onOpenPreview?: () => void;
  resolveSession?: (sessionId: string) => HandoffTarget | undefined;
}

export interface DisclosureState {
  isOpen: (key: string, live: boolean) => boolean;
  toggle: (key: string, open: boolean) => void;
}

/** The changed files of the latest result, when its reply did not list them. */
export interface LatestResult {
  changes?: ChangeStat | null;
  notes: ChangeNote[];
}

/**
 * Conversation timeline. The conversation's own agent speaks as plain text;
 * anyone else is named. Work before a reply folds under one `TurnFold` line,
 * what the other side of a chat cannot see sits in one `.band`. Stable entry
 * ids keep keys stable across updates.
 */
export function Timeline({
  session,
  entries,
  asksById,
  bandCaption,
  disclosure,
  cb,
  commands = false,
  latest,
}: {
  session: Session;
  entries: SessionEntry[];
  asksById: Map<string, Ask>;
  bandCaption?: string;
  disclosure?: DisclosureState;
  cb?: TimelineCallbacks;
  /** Open steps show their commands and results, not only what they were for. */
  commands?: boolean;
  latest?: LatestResult;
}) {
  const plan = planTimeline(entries);
  const folds = new Map(
    turnFolds(entries, { plan, running: session.status === "running", chat: session.place.kind === "chat" }).map((f) => [f.start, f]),
  );
  // An answer that arrived as the owner's message is that message; the ask above it keeps its question only.
  const answered = useMemo(
    () => new Set(entries.flatMap((e) => (e.kind === "message" && e.speaker.kind === "owner" && e.ask_id ? [e.ask_id] : []))),
    [entries],
  );
  const lastResult = [...entries].reverse().find((e) => e.kind === "message" && splitChanges(e.text ?? "").notes.length)?.id;

  // Contiguous in-band groups render inside one `.band`; the entry that
  // closes the band renders outside it. A turn fold never starts in a band.
  const segments: Array<{ band: boolean; fold?: TurnFoldRun; groups: TimelineGroup[] }> = [];
  let i = 0;
  while (i < plan.length) {
    const g = plan[i]!;
    const fold = folds.get(i);
    if (g.bandStart) {
      const groups: TimelineGroup[] = [g];
      let j = i + 1;
      while (j < plan.length && plan[j]!.inBand && !plan[j]!.bandStart) {
        groups.push(plan[j]!);
        j += 1;
      }
      segments.push({ band: true, groups });
      i = j;
    } else if (fold) {
      segments.push({ band: false, fold, groups: plan.slice(fold.start, fold.end) });
      i = fold.end;
    } else {
      segments.push({ band: false, groups: [g] });
      i += 1;
    }
  }

  const item = (g: TimelineGroup) => (
    <TimelineItem
      key={g.entry.id}
      session={session}
      entry={g.entry}
      sameSpeaker={g.sameSpeaker}
      disclosure={disclosure}
      ask={g.entry.ask_id ? asksById.get(g.entry.ask_id) : undefined}
      answered={!!g.entry.ask_id && answered.has(g.entry.ask_id)}
      changes={g.entry.id === lastResult ? session.changes : undefined}
      cb={cb}
    />
  );

  return (
    <>
      {segments.map((seg) => {
        const head = seg.groups[0]!;
        const first = head.entry.id;
        if (seg.fold) {
          const f = seg.fold;
          const e = head.entry;
          const work = seg.groups.map((g) => g.entry);
          // Prefixed: a run that starts with a tool entry would share its work block's key.
          const foldKey = `turn:${session.id}:${e.seq}`;
          return (
            <Fragment key={`turn-${first}`}>
              {head.sameSpeaker ? null : <Speaker entry={e} session={session} />}
              <TurnFold
                foldKey={foldKey}
                live={f.live}
                summary={workSummary(work.flatMap(stepsOf))}
                span={spanLabel(f.seconds)}
                now={liveStep(work, f, commands)}
                open={disclosure?.isOpen(foldKey, f.live) ?? false}
                onToggle={(next) => disclosure?.toggle(foldKey, next)}
              >
                <Steps entries={work} live={f.live} commands={commands} sessionId={session.id} />
              </TurnFold>
            </Fragment>
          );
        }
        if (!seg.band) return <Fragment key={first}>{seg.groups.map(item)}</Fragment>;
        return (
          <div className="band" key={`band-${first}`}>
            {bandCaption ? <div className="cap">{bandCaption}</div> : null}
            {seg.groups.map(item)}
          </div>
        );
      })}
      {latest?.notes.length ? (
        <ResultCard notes={latest.notes} changes={latest.changes} onOpen={cb?.onOpenChanges} onPreview={cb?.onOpenPreview} />
      ) : null}
    </>
  );
}

/** The step a running stretch is at: the agent's last remark, or the call after it. */
function liveStep(work: SessionEntry[], fold: TurnFoldRun, commands: boolean): string {
  const last = [...work].reverse().find((e) => e.kind === "message" || (e.kind === "tool" && stepsOf(e).length));
  if (!last) return "";
  if (last.kind === "message") return workSteps([last])[0]?.text ?? "";
  return commands ? fold.now : stepText(stepsOf(last).at(-1)!, true);
}

/** The steps of a stretch of work, with their commands when asked for. */
function Steps({
  entries,
  live,
  commands,
  sessionId,
}: {
  entries: SessionEntry[];
  live: boolean;
  commands: boolean;
  sessionId: string;
}) {
  if (!commands) {
    const steps = workSteps(entries);
    return (
      <ol className="worksteps">
        {steps.map((s, i) => (
          <li key={s.id} className={live && i === steps.length - 1 ? "now" : undefined}>
            {s.text}
            {s.tools.some((t) => t.status === "error") ? <small>有一步没成功，换了做法</small> : null}
          </li>
        ))}
      </ol>
    );
  }
  return (
    <div className="worklog">
      {entries.map((e) =>
        e.kind === "message" ? (
          <div key={e.id} className="workremark">
            <Markdown text={e.text ?? ""} />
          </div>
        ) : e.kind === "thought" ? (
          <ThoughtNote key={e.id} text={e.text ?? ""} />
        ) : (
          <ToolLines key={e.id} entry={e} sessionId={sessionId} />
        ),
      )}
    </div>
  );
}

/** A tool entry's calls with the reasoning between them; a call opens its input and result. */
function ToolLines({ entry, sessionId }: { entry: SessionEntry; sessionId: string }) {
  const steps: ToolCall[] = stepsOf(entry);
  const thoughtsAt = (from: number, to: number) =>
    (entry.thoughts ?? [])
      .filter((t) => t.after >= from && t.after <= to)
      .map((t, i) => <ThoughtNote key={`t${from}-${i}`} text={t.text} />);
  return (
    <>
      {thoughtsAt(-Infinity, 0)}
      {steps.map((s, i) => (
        <Fragment key={i}>
          <StepLine step={s} source={{ sessionId, seq: entry.seq, index: i }} />
          {thoughtsAt(i + 1, i + 1 === steps.length ? Infinity : i + 1)}
        </Fragment>
      ))}
    </>
  );
}

/** Who speaks, for everyone but the conversation's own agent. */
function Speaker({ entry: e, session }: { entry: SessionEntry; session: Session }) {
  const who = e.speaker;
  if (who.kind === "owner" || who.id === session.actor.id) return null;
  return (
    <div className="speaker">
      {who.kind === "person" ? <Pav name={who.name} /> : <Aic actor={who} />}
      <b>{who.name}</b>
      <span>{clock(e.at)}</span>
    </div>
  );
}

/** One entry; re-renders only when its own props change (typing, a
 * streamed tail or another entry leave it alone). */
const TimelineItem = memo(function TimelineItem({
  session,
  entry: e,
  sameSpeaker,
  disclosure,
  ask,
  answered,
  changes,
  cb,
}: {
  session: Session;
  entry: SessionEntry;
  sameSpeaker: boolean;
  disclosure?: DisclosureState;
  ask?: Ask;
  /** The owner's answer follows as a message of its own. */
  answered: boolean;
  changes?: ChangeStat | null;
  cb?: TimelineCallbacks;
}) {
  if (e.kind === "divider") {
    return <div className="day">{e.label ?? e.text}</div>;
  }

  if (e.kind === "handoff") {
    return <A2aRow entry={e} cb={cb} />;
  }

  if (e.kind === "note") {
    return (
      <div className="note">
        {e.icon ? <Icon name={e.icon as IconName} /> : null}
        {e.text}
      </div>
    );
  }

  const speaker = sameSpeaker ? null : <Speaker entry={e} session={session} />;

  if (e.kind === "thought") {
    return (
      <div>
        {speaker}
        <ThoughtNote text={e.text ?? ""} />
      </div>
    );
  }

  if (e.kind === "ask") {
    if (!ask) return null;
    const own = ask.session_id === session.id || (ask.also_shown_in ?? []).includes(session.id);
    if (!own) {
      const from = cb?.resolveSession?.(ask.session_id)?.actor ?? e.speaker;
      return (
        <div>
          <Speaker entry={{ ...e, speaker: from }} session={session} />
          <AskCard
            ask={ask}
            mode="mini"
            onAnswer={cb?.onAnswer}
            onExtra={cb?.onAskExtra}
            onOpenSession={cb?.onOpenSession}
          />
        </div>
      );
    }
    // Still open: it waits above the composer.
    if (ask.state === "open") return null;
    if (answered) return <div className="asked">{questionLine(ask.question)}</div>;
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

  if (e.kind === "tool") {
    const steps = stepsOf(e);
    const blockKey = `${session.id}:${e.seq}`;
    const live = e.live ?? false;
    const last = steps[steps.length - 1];
    return (
      <div>
        {speaker}
        <WorkBlock
          blockKey={blockKey}
          live={live}
          duration={e.duration ?? undefined}
          steps={steps}
          thoughts={e.thoughts ?? undefined}
          now={last ? stepText(last, true) : ""}
          open={disclosure?.isOpen(blockKey, live) ?? false}
          onToggle={(next) => disclosure?.toggle(blockKey, next)}
          source={{ sessionId: session.id, seq: e.seq }}
        />
      </div>
    );
  }

  if (e.kind === "message") {
    const { text, notes } = splitChanges(e.text ?? "");
    if (e.speaker.kind === "owner") {
      const via = e.via ?? e.signature?.via;
      return (
        <div className={`me${ask ? " reply" : ""}`}>
          <div className="b">
            <Markdown text={e.text ?? ""} />
          </div>
          <div className="tm">
            {via ? <Icon name={via as IconName} /> : null}
            {clock(e.at)}
          </div>
        </div>
      );
    }
    if (e.speaker.kind === "person") {
      return (
        <div className="in">
          {speaker}
          <div className="b other">
            <Markdown text={e.text ?? ""} />
          </div>
        </div>
      );
    }
    if (e.speaker.id !== session.actor.id) {
      return (
        <div className="from">
          <Aic actor={e.speaker} />
          <div className="frombody">
            <b>{e.speaker.name}</b> 转来：
            <Markdown text={text} />
          </div>
        </div>
      );
    }
    return (
      <div className="say" title={clock(e.at)}>
        {e.live ? (
          <div data-stream={session.id}>
            <Markdown text={text} streaming />
            <span className="cur" />
          </div>
        ) : (
          <Markdown text={text} />
        )}
        {notes.length && !e.live ? (
          <ResultCard
            notes={notes}
            changes={changes}
            onOpen={cb?.onOpenChanges}
            onPreview={changes ? cb?.onOpenPreview : undefined}
          />
        ) : null}
      </div>
    );
  }

  return null;
});

/**
 * One agent writing to another: who to whom, what it said, and a chip that
 * opens the other conversation. spawn/send name the other session's actor as
 * the listener; inbox and child_ended name it as the speaker.
 */
export function A2aRow({ entry, cb }: { entry: SessionEntry; cb?: TimelineCallbacks }) {
  const h = entry.handoff ?? {};
  const otherId =
    h.direction === "spawn" || h.direction === "child_ended"
      ? (h.child_session_id ?? "")
      : h.direction === "send"
        ? (h.to_session_id ?? "")
        : (h.from_session_id ?? "");
  const other = otherId ? cb?.resolveSession?.(otherId) : undefined;
  const otherActor: ActorRef = other?.actor ?? {
    kind: h.child_worker ? "worker" : "agent",
    id: h.child_worker ?? h.to_agent_id ?? h.from_agent_id ?? otherId,
    name: h.child_worker ?? h.to_agent_id ?? h.from_agent_id ?? otherId,
  };
  const inbound = h.direction === "inbox" || h.direction === "child_ended";
  const { text } = splitChanges(entry.text ?? "");
  return (
    <div className="from a2a">
      <Aic actor={otherActor} />
      <div className="frombody">
        <div className="fromhead">
          {inbound ? (
            <>
              <b>{otherActor.name}</b> {h.direction === "child_ended" ? "做完了" : "发来"}
            </>
          ) : (
            <>
              {h.direction === "spawn" ? "交给" : "发给"} <b>{otherActor.name}</b>
            </>
          )}
          {entry.at ? <span className="t">{clock(entry.at)}</span> : null}
          {otherId ? (
            <button type="button" className="chip" onClick={() => cb?.onSplit?.(otherId)} title="打开那个对话">
              {other?.worker && other.state ? <StateGlyph state={other.state} /> : null}
              <span className="el">{other?.where || "打开"}</span>
              {other?.add ? (
                <span className="mono">
                  <span className="add">{other.add}</span> <span className="del">{other.del}</span>
                </span>
              ) : null}
              <Icon name="upright" />
            </button>
          ) : null}
        </div>
        <span className="clamp">{text}</span>
      </div>
    </div>
  );
}
