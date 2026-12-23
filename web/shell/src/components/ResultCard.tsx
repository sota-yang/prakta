import type { ChangeStat } from "../api/types";
import { Icon } from "../icons";
import type { ChangeNote } from "./changeNotes";
import { Button } from "./controls";

/** `+24 −7` of a branch, nothing when it has no changes. */
export function ChangeCount({ changes }: { changes?: ChangeStat | null }) {
  const count = (text: string | null | undefined) => (text && /[1-9]/.test(text) ? text : null);
  const added = count(changes?.added);
  const removed = count(changes?.removed);
  if (!added && !removed) return null;
  return (
    <span className="mono changecount">
      {added ? <span className="add">{added}</span> : null}
      {removed ? <span className="del">{removed}</span> : null}
    </span>
  );
}

const SHOWN = 6;

/** What a coding agent changed, one line per file in its own words; each opens that file's changes. */
export function ResultCard({
  notes,
  changes,
  onOpen,
  onPreview,
}: {
  notes: ChangeNote[];
  /** The branch's totals; only the latest card knows them. */
  changes?: ChangeStat | null;
  onOpen?: (path?: string) => void;
  onPreview?: () => void;
}) {
  const rest = notes.length - SHOWN;
  return (
    <section className="result" aria-label="改了哪些文件">
      <div className="resulthead">
        <span>改了 {notes.length} 个文件</span>
        <ChangeCount changes={changes} />
        <span className="sp" />
        {onPreview ? (
          <Button size="sm" variant="quiet" onClick={onPreview}>
            打开预览
          </Button>
        ) : null}
        {onOpen ? (
          <Button size="sm" onClick={() => onOpen()}>
            看改动
          </Button>
        ) : null}
      </div>
      {notes.slice(0, SHOWN).map((n) => (
        <button key={n.path} type="button" className="resultfile" disabled={!onOpen} onClick={() => onOpen?.(n.path)}>
          {n.why ? <span className="why">{n.why}</span> : <Icon name="doc" />}
          <span className="mono el" title={n.path}>
            {n.path}
          </span>
        </button>
      ))}
      {rest > 0 && onOpen ? (
        <button type="button" className="resultfile more" onClick={() => onOpen()}>
          还有 {rest} 个文件
        </button>
      ) : null}
    </section>
  );
}
