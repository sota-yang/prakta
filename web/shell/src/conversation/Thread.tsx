import { Fragment, memo, useMemo, type ReactNode } from "react";
import { useActionRuns } from "../api/plugins";
import { useAsk, useSessions } from "../api/queries";
import { useOutputs } from "../api/outputs";
import { useTask } from "../api/tasks";
import { cjkSpace, type ActionRun, type Session, type SessionEntry, type Shape } from "../api/types";
import { AnsweredAsk } from "../asks/AskCard";
import { Icon, type IconName } from "../icons";
import { OutputCard } from "../outputs/OutputCard";
import { ShapeView } from "../plugins/ShapeView";
import { TaskCard } from "../tasks/TaskCard";
import { TeamCard } from "../tasks/TeamCard";
import { cx } from "../ui/controls";
import { LongText } from "../ui/LongText";
import { Markdown } from "../ui/Markdown";
import { ActorMark, PluginMark } from "../ui/marks";
import { clock } from "../ui/when";
import { splitChanges } from "./changeNotes";
import { planTimeline, spanLabel, turnFolds, type TimelineGroup, type TurnFold } from "./timelineModel";
import { WorkFold } from "./WorkFold";

/** Where things of a conversation are looked at. */
export interface OpenBeside {
  output: (id: string) => void;
  worker: (sessionId: string) => void;
  /** Everything about the task, next to its conversation. */
  overview?: () => void;
}

/** Something that came of a conversation and is no entry of it; it stands after what was there at its time. */
export interface Placed {
  id: string;
  at: string;
  body: ReactNode;
}

type Part =
  | { kind: "one"; entry: SessionEntry }
  | { kind: "work"; fold: TurnFold; entries: SessionEntry[] }
  | { kind: "unseen"; entries: SessionEntry[] };

function partsOf(entries: SessionEntry[], plan: TimelineGroup[], folds: Map<number, TurnFold>): Part[] {
  const parts: Part[] = [];
  for (let i = 0; i < plan.length; ) {
    const fold = folds.get(i);
    if (plan[i]!.bandStart) {
      let end = i + 1;
      while (end < plan.length && plan[end]!.inBand && !plan[end]!.bandStart) end += 1;
      parts.push({ kind: "unseen", entries: entries.slice(i, end) });
      i = end;
    } else if (fold) {
      parts.push({ kind: "work", fold, entries: entries.slice(fold.start, fold.end) });
      i = fold.end;
    } else {
      parts.push({ kind: "one", entry: plan[i]!.entry });
      i += 1;
    }
  }
  return parts;
}

/**
 * What was said and done, in order. The conversation's own Bot or Worker
 * speaks as plain text, the owner in a bubble on the right, anyone else in one
 * on the left; work before a reply is folded into one line.
 */
export function Thread({
  session,
  entries,
  open,
  taskId,
  placed = [],
}: {
  session: Session;
  entries: SessionEntry[];
  open: OpenBeside;
  /** The task it is the conversation of. */
  taskId?: string;
  placed?: readonly Placed[];
}) {
  const chat = session.place.kind === "chat";
  const running = session.status === "running";
  const parts = useMemo(() => {
    const plan = planTimeline(entries, chat);
    return partsOf(entries, plan, new Map(turnFolds(entries, { plan, running, chat }).map((f) => [f.start, f])));
  }, [chat, entries, running]);
  // The owner's answer that came as a message is that message; the question above it is not repeated.
  const answered = useMemo(
    () => new Set(entries.flatMap((e) => (e.kind === "message" && e.speaker.kind === "owner" && e.ask_id ? [e.ask_id] : []))),
    [entries],
  );
  const firstSpawn = entries.find((e) => e.kind === "handoff" && e.handoff?.direction === "spawn")?.id;
  const runs = (useActionRuns(session.id).data?.items ?? [])
    .filter((r) => r.shape || r.caller === "owner")
    .map((r) => ({ id: r.id, at: r.created_at, body: <RunCard run={r} sessionId={session.id} /> }));
  const between = (from: string | undefined, to: string | undefined) =>
    [...runs, ...placed].filter(({ at }) => (from === undefined || Date.parse(at) >= Date.parse(from)) && (to === undefined || Date.parse(at) < Date.parse(to)));
  const startOf = (part: Part | undefined) => (part ? (part.kind === "one" ? part.entry : part.entries[0]!).at : undefined);

  const one = (e: SessionEntry) => (
    <Entry
      key={e.id}
      entry={e}
      session={session}
      open={open}
      taskId={taskId}
      team={e.id === firstSpawn}
      repeated={e.kind === "ask" && !!e.ask_id && answered.has(e.ask_id)}
    />
  );
  return (
    <>
      {parts.map((part, i) => {
        const key = part.kind === "one" ? part.entry.id : `${part.kind}-${part.entries[0]!.id}`;
        return (
          <Fragment key={key}>
            {part.kind === "one" ? (
              one(part.entry)
            ) : part.kind === "work" ? (
              <WorkFold entries={part.entries} sessionId={session.id} live={part.fold.live} span={spanLabel(part.fold.seconds)} />
            ) : (
              <div className="unseen">
                <small>{session.is_group ? "群内不可见" : "对方不可见"}</small>
                {part.entries.map(one)}
              </div>
            )}
            {between(i ? startOf(part) : undefined, startOf(parts[i + 1])).map((p) => (
              <Fragment key={p.id}>{p.body}</Fragment>
            ))}
          </Fragment>
        );
      })}
    </>
  );
}

const Entry = memo(function Entry({
  entry: e,
  session,
  open,
  team,
  repeated,
  taskId,
}: {
  entry: SessionEntry;
  session: Session;
  open: OpenBeside;
  taskId?: string;
  /** The first hand-over of work, where all of it is shown. */
  team: boolean;
  repeated: boolean;
}): ReactNode {
  switch (e.kind) {
    case "divider":
      return <div className="day">{e.label ?? e.text}</div>;
    case "note":
      return (
        <div className="work">
          <Icon name={(e.icon as IconName) ?? "tick"} />
          {e.text}
        </div>
      );
    case "brief":
      return (
        <div className="them">
          <small>来自 {e.speaker.name}</small>
          <div>
            <LongText text={e.text ?? ""} />
          </div>
        </div>
      );
    case "task":
      return e.task_id ? <TaskCard taskId={e.task_id} title={e.text ?? ""} /> : null;
    case "output":
      return e.output ? <MadeHere sessionId={session.id} made={e.output} onOpen={open.output} /> : null;
    case "ask":
      return e.ask_id && !repeated ? <PastAsk id={e.ask_id} /> : null;
    case "handoff":
      return <Handover entry={e} taskId={taskId} open={open} team={team} />;
    case "tool":
    case "thought":
      return <WorkFold entries={[e]} sessionId={session.id} live={!!e.live} span={e.duration ?? undefined} />;
    case "message":
      return <Said entry={e} session={session} />;
  }
});

function Said({ entry: e, session }: { entry: SessionEntry; session: Session }) {
  const at = clock(e.at);
  if (e.speaker.kind === "owner") {
    // In a chat with others the owner speaks to the Bot, or in the chat as themselves.
    const toBot = session.place.kind === "chat" && e.side_talk;
    return (
      <div className={toBot ? "tell" : "me"} title={at}>
        {toBot ? "给 Bot 的指示：" : null}
        <LongText text={e.text ?? ""} />
      </div>
    );
  }
  if (e.speaker.kind === "person" || e.speaker.id !== session.actor.id) {
    return (
      <div className="them" title={at}>
        <small>{e.speaker.name}</small>
        <div>
          <LongText text={e.text ?? ""} />
        </div>
      </div>
    );
  }
  return (
    <div className="say" title={at}>
      <Markdown text={splitChanges(e.text ?? "").text} streaming={e.live} />
    </div>
  );
}

function PastAsk({ id }: { id: string }) {
  const ask = useAsk(id).data;
  // One still open waits above the box to type in.
  return ask && ask.state !== "open" ? <AnsweredAsk ask={ask} /> : null;
}

function MadeHere({ sessionId, made, onOpen }: { sessionId: string; made: NonNullable<SessionEntry["output"]>; onOpen: (id: string) => void }) {
  const now = useOutputs(sessionId).data?.items.find((o) => o.id === made.id);
  return <OutputCard output={{ ...made, title: now?.title ?? made.name }} changes={now?.changes} onOpen={() => onOpen(made.id)} />;
}

/** Work handed to another Bot or Worker, and handed back. */
function Handover({ entry: e, taskId, open, team }: { entry: SessionEntry; taskId?: string; open: OpenBeside; team: boolean }) {
  const h = e.handoff ?? {};
  const back = h.direction === "inbox" || h.direction === "child_ended";
  const other = h.direction === "send" ? h.to_session_id : h.direction === "inbox" ? h.from_session_id : h.child_session_id;
  const task = useTask(h.direction === "spawn" ? taskId : undefined).data;
  const session = useSessions().data?.items.find((s) => s.id === other);
  if (h.direction === "spawn" && task?.workers.some((w) => w.id === other)) {
    return team ? <TeamCard task={task} onOpen={open.worker} onAll={open.overview ?? (() => open.worker(other!))} /> : null;
  }
  const name = session?.actor.name ?? h.child_worker ?? h.to_agent_id ?? h.from_agent_id ?? "其他对话";
  const lines = splitChanges(e.text ?? "").text.split("\n").filter((l) => l.trim());
  // A report opens with who ended where and how; then come the Worker's words.
  const line =
    h.direction === "child_ended"
      ? [lines[0]?.replace(/。$/, ""), lines[1]]
      : [cjkSpace(`${back ? "" : h.direction === "spawn" ? "委派" : "发送给"}${name}${back ? "回复" : ""}`), lines[0]];
  return (
    <button type="button" className="work" disabled={!other} title={clock(e.at)} onClick={() => open.worker(other!)}>
      {session ? <ActorMark actor={session.actor} /> : <Icon name="tick" />}
      <span className="el">{line.filter(Boolean).join("：")}</span>
    </button>
  );
}

function RunCard({ run, sessionId }: { run: ActionRun; sessionId: string }) {
  const shape = run.shape as unknown as Shape | null;
  if (!shape) {
    return (
      <div className={cx("work", run.status === "failed" && "bad")}>
        {run.status === "running" ? <span className="spin" /> : <Icon name={run.status === "failed" ? "close" : "tick"} />}
        {run.title}
        {run.text ? `：${run.text}` : null}
      </div>
    );
  }
  return (
    <section className="widget" aria-label={run.title}>
      <header>
        <PluginMark id={run.plugin_id} />
        <h3>{run.title}</h3>
      </header>
      <ShapeView shape={shape} sessionId={sessionId} lead />
    </section>
  );
}
