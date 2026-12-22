import type { LiveTail } from "../api/liveCache";
import type { ActorRef, SessionEntry } from "../api/types";
import { Markdown } from "./Markdown";
import { NameLine } from "./NameLine";
import { isPrivate, speakerKey, turnFolds } from "./timelineModel";

/**
 * After the timeline: the reply streaming in (`LivePartial` frames), or a
 * "在想…" row while the agent works and nothing has streamed yet — unless
 * the timeline ends in a turn fold, whose live row already says so.
 */
export function LiveTailRow({
  actor,
  entries,
  tail,
  working,
}: {
  actor: ActorRef;
  /** The timeline: a run of the same speaker keeps one name line. */
  entries: SessionEntry[];
  tail?: LiveTail;
  working: boolean;
}) {
  const said = tail?.said ?? "";
  if (!said) {
    if (!working || turnFolds(entries).at(-1)?.runEnd === entries.length) return null;
    return (
      <div className="live-tail" role="status">
        <NameLine actor={actor} extra={<span className="wd thinking">思考中…</span>} />
      </div>
    );
  }
  const last = entries[entries.length - 1];
  const continues = !!last && !isPrivate(last) && speakerKey(last) === `ag:${actor.id}`;
  return (
    <div className="live-tail">
      {continues ? null : <NameLine actor={actor} />}
      <div className="lm">
        <div className="b agent plain" data-stream="">
          <Markdown text={said} streaming />
          <span className="cur" />
        </div>
      </div>
    </div>
  );
}
