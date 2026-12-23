import { useCallback, useMemo } from "react";
import type { OutputComment } from "../api/types";
import { useDraft } from "../conversation/drafts";
import { useShell } from "../frame/shell";

/** What the owner wants changed at one place, kept until all are sent together. */
export type Note = OutputComment;

export interface Notes {
  list: readonly Note[];
  add: (note: Note) => void;
  remove: (index: number) => void;
  clear: () => void;
}

export function useNotes(outputId: string): Notes {
  const shell = useShell();
  const [raw, setRaw] = useDraft(shell.drafts, `notes:${outputId}`);
  const list = useMemo<readonly Note[]>(() => (raw ? (JSON.parse(raw) as Note[]) : []), [raw]);
  const write = useCallback((next: readonly Note[]) => setRaw(next.length ? JSON.stringify(next) : ""), [setRaw]);
  return useMemo(
    () => ({
      list,
      add: (note) => write([...list, note]),
      remove: (index) => write(list.filter((_, i) => i !== index)),
      clear: () => write([]),
    }),
    [list, write],
  );
}
