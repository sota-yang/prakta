import { Fragment, memo, type CSSProperties } from "react";
import { Icon, type IconName } from "../icons";
import { clock, hueOf, type ActorRef, type Ask, type Session, type SessionEntry } from "../api/types";
import { Aic } from "./Avatar";
import { AskCard, questionLine, type AnswerFn } from "./AskCard";
import { Markdown } from "./Markdown";
import { NameLine } from "./NameLine";
import { StateGlyph } from "./StateGlyph";
import { TurnFold } from "./TurnFold";
import { WorkBlock } from "./WorkBlock";
import {
  planTimeline,
  stepLabel,
  stepsOf,
  turnFolds,
  workedFor,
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
  resolveSession?: (sessionId: string) => HandoffTarget | undefined;
}

export interface DisclosureState {
  isOpen: (key: string, live: boolean) => boolean;
  toggle: (key: string, open: boolean) => void;
}

/**
 * Conversation timeline. Emits the prototype DOM: runs of the same speaker
 * share one name line, side-talk entries wrap in one `.band`, an agent's or
 * worker's process before its final message folds under one `TurnFold` row,
 * asks render in place. Stable entry ids keep keys stable across updates.
 */
export function Timeline({
  session,
  entries,
  asksById,
  bandCaption,
  disclosure,
  cb,
}: {
  session: Session;
  entries: SessionEntry[];
  asksById: Map<string, Ask>;
  bandCaption?: string;
  disclosure?: DisclosureState;
  cb?: TimelineCallbacks;
}) {
  const plan = planTimeline(entries);
  const folds = new Map(
    turnFolds(entries, { plan, running: session.status === "running", chat: session.place.kind === "chat" }).map((f) => [f.start, f]),
  );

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

  return (
    <>
      {segments.map((seg) => {
        const head = seg.groups[0]!;
        const first = head.entry.id;
        const inner = seg.groups.map((g) => (
          <TimelineItem
            key={g.entry.id}
            session={session}
            entry={g.entry}
            sameSpeaker={seg.fold ? true : g.sameSpeaker}
            disclosure={disclosure}
            asksById={asksById}
            cb={cb}
          />
        ));
        if (seg.fold) {
          const f = seg.fold;
          const e = head.entry;
          // Prefixed: a run that starts with a tool entry would share its work block's key.
          const foldKey = `turn:${session.id}:${e.seq}`;
          const time = e.kind === "message" && e.speaker.kind !== "worker" ? clock(e.at) : undefined;
          return (
            <div key={`turn-${first}`}>
              {head.sameSpeaker ? null : <NameLine actor={e.speaker} time={time} />}
              <TurnFold
                foldKey={foldKey}
                live={f.live}
                summary={workedFor(f)}
                now={f.now}
                open={disclosure?.isOpen(foldKey, f.live) ?? false}
                onToggle={(next) => disclosure?.toggle(foldKey, next)}
              >
                {inner}
              </TurnFold>
            </div>
          );
        }
        if (!seg.band) return <Fragment key={first}>{inner}</Fragment>;
        return (
          <div className="band" key={`band-${first}`}>
            {bandCaption ? <div className="cap">{bandCaption}</div> : null}
            {inner}
          </div>
        );
      })}
    </>
  );
}

/** One entry; re-renders only when its own props change (typing, a
 * streamed tail or another entry leave it alone). */
const TimelineItem = memo(function TimelineItem({
  session,
  entry: e,
  sameSpeaker,
  disclosure,
  asksById,
  cb,
}: {
  session: Session;
  entry: SessionEntry;
  sameSpeaker: boolean;
  disclosure?: DisclosureState;
  asksById: Map<string, Ask>;
  cb?: TimelineCallbacks;
}) {
  if (e.kind === "divider") {
    return <div className="day">{e.label ?? e.text}</div>;
  }

  if (e.kind === "handoff") {
    return <A2aRow entry={e} session={session} cb={cb} />;
  }

  if (e.kind === "note") {
    return (
      <div className="lm">
        <div className="note">
          {e.icon ? <Icon name={e.icon as IconName} /> : null}
          {e.text}
        </div>
      </div>
    );
  }

  if (e.kind === "thought") {
    return (
      <div>
        {sameSpeaker ? null : <NameLine actor={e.speaker} />}
        <div className="lm">
          <details className="thought-fold">
            <summary>思考</summary>
            <div className="thought">{e.text}</div>
          </details>
        </div>
      </div>
    );
  }

  if (e.kind === "ask" && e.ask_id) {
    const ask = asksById.get(e.ask_id);
    if (!ask) return null;
    const own = ask.session_id === session.id || (ask.also_shown_in ?? []).includes(session.id);
    if (!own) {
      const from = cb?.resolveSession?.(ask.session_id)?.actor ?? e.speaker;
      return (
        <div>
          <NameLine actor={from} />
          <div className="lm">
            <AskCard
              ask={ask}
              mode="mini"
              onAnswer={cb?.onAnswer}
              onExtra={cb?.onAskExtra}
              onOpenSession={cb?.onOpenSession}
            />
          </div>
        </div>
      );
    }
    return (
      <div>
        {sameSpeaker ? null : <NameLine actor={e.speaker} />}
        <div className="lm">
          <AskCard
            ask={ask}
            mode="conv"
            onAnswer={cb?.onAnswer}
            onExtra={cb?.onAskExtra}
            onOpenSession={cb?.onOpenSession}
            onDraft={cb?.onDraft}
          />
        </div>
      </div>
    );
  }

  if (e.kind === "tool") {
    const steps = stepsOf(e);
    const blockKey = `${session.id}:${e.seq}`;
    const live = e.live ?? false;
    const open = disclosure?.isOpen(blockKey, live) ?? false;
    return (
      <div>
        {sameSpeaker ? null : <NameLine actor={e.speaker} />}
        <div className="lm">
          <WorkBlock
            blockKey={blockKey}
            live={live}
            duration={e.duration ?? undefined}
            steps={steps}
            thoughts={e.thoughts ?? undefined}
            now={stepLabel(steps[steps.length - 1])}
            open={open}
            onToggle={(next) => disclosure?.toggle(blockKey, next)}
            source={{ sessionId: session.id, seq: e.seq }}
          />
        </div>
      </div>
    );
  }

  if (e.kind === "message") {
    if (e.speaker.kind === "owner") {
      const via = e.via ?? e.signature?.via;
      const answered = e.ask_id ? asksById.get(e.ask_id) : undefined;
      return (
        <div className="me">
          <div className="b">
            <Markdown text={e.text ?? ""} />
          </div>
          <div className="tm">
            {answered ? <span className="ansof">回答「{questionLine(answered.question)}」</span> : null}
            {via ? <Icon name={via as IconName} /> : null}
            {clock(e.at)}
          </div>
        </div>
      );
    }
    if (e.speaker.kind === "person") {
      return (
        <div className="in">
          {sameSpeaker ? null : <NameLine personName={e.speaker.name} time={clock(e.at)} />}
          <div className="lm">
            <div className="b other">
              <Markdown text={e.text ?? ""} />
            </div>
          </div>
        </div>
      );
    }
    const time = e.speaker.kind === "worker" ? undefined : clock(e.at);
    return (
      <div>
        {sameSpeaker ? null : <NameLine actor={e.speaker} time={time} />}
        <div className="lm">
          {e.live ? (
            <div className="b agent plain" data-stream={session.id}>
              <Markdown text={e.text ?? ""} streaming />
              <span className="cur" />
            </div>
          ) : (
            <div className="b agent plain">
              <Markdown text={e.text ?? ""} />
            </div>
          )}
        </div>
      </div>
    );
  }

  return null;
});

/**
 * Agent-to-agent row (`.nl.a2a` + clamped bubble), mirroring `a2aRow`.
 * spawn/send name the other session's actor as the listener; inbox and
 * child_ended name it as the speaker. The chip opens the other session.
 */
export function A2aRow({
  entry,
  session,
  cb,
}: {
  entry: SessionEntry;
  session: Session;
  cb?: TimelineCallbacks;
}) {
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
  const from = inbound ? otherActor : entry.speaker;
  const to = inbound ? session.actor : otherActor;
  const hue = (a: ActorRef) => (a.kind === "agent" ? hueOf(a.color) : undefined);
  const nameStyle = (a: ActorRef) =>
    hue(a) != null ? ({ "--h": String(hue(a)) } as CSSProperties) : undefined;
  return (
    <>
      <div className="nl a2a">
        <Aic actor={from} />
        <b className={from.kind === "agent" ? "agn" : undefined} style={nameStyle(from)}>
          {from.name}
        </b>
        <span className="wd">发给</span>
        <b className={to.kind === "agent" ? "agn" : undefined} style={nameStyle(to)}>
          {to.name}
        </b>
        {entry.at ? <span className="t">{clock(entry.at)}</span> : null}
        {otherId ? (
          <button type="button" className="chip" onClick={() => cb?.onSplit?.(otherId)} title="分屏打开">
            {other?.worker && other.state ? <StateGlyph state={other.state} /> : null}
            <span className={other && !other.worker ? undefined : "mono"}>{other?.where ?? h.cwd ?? otherId}</span>
            {other?.add ? (
              <span className="mono">
                <span className="add">{other.add}</span> <span className="del">{other.del}</span>
              </span>
            ) : null}
            <Icon name="upright" />
          </button>
        ) : null}
      </div>
      <div className="lm">
        <div className="b agent">
          <span className="clamp">{entry.text}</span>
        </div>
      </div>
    </>
  );
}
