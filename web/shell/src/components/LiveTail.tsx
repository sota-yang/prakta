import type { LiveTail } from "../api/liveCache";
import type { SessionEntry } from "../api/types";
import { splitChanges } from "./changeNotes";
import { Markdown } from "./Markdown";
import { turnFolds } from "./timelineModel";

/**
 * After the timeline: the reply streaming in (`LivePartial` frames), or a
 * "思考中…" row while the agent works and nothing has streamed yet — unless
 * the timeline ends in a turn fold, whose live row already says so.
 */
export function LiveTailRow({
  entries,
  tail,
  working,
}: {
  entries: SessionEntry[];
  tail?: LiveTail;
  working: boolean;
}) {
  const said = tail?.said ?? "";
  if (!said) {
    if (!working || turnFolds(entries).at(-1)?.runEnd === entries.length) return null;
    return (
      <div className="live-tail thinking" role="status">
        <span className="st run" aria-hidden="true" />
        思考中…
      </div>
    );
  }
  return (
    <div className="live-tail say" data-stream="">
      <Markdown text={splitChanges(said).text} streaming />
      <span className="cur" />
    </div>
  );
}
