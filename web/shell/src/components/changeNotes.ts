import type { SessionEntry } from "../api/types";

/** One changed file and what changed in it, in the agent's words. */
export interface ChangeNote {
  path: string;
  why: string;
}

const BLOCK = /(?:^|\n)[ \t]*(`{3,}|~{3,})[ \t]*changes[ \t]*\r?\n([\s\S]*?)(?:\r?\n[ \t]*\1[ \t]*(?=\r?\n|$)|$)/;

/**
 * Lifts the closing `changes` block out of a coding agent's reply (its task
 * asks for one line per file, `path: what changed`), so the shell can show it
 * as a card. A block still being written is taken out too.
 */
export function splitChanges(text: string): { text: string; notes: ChangeNote[] } {
  const m = BLOCK.exec(text);
  if (!m) return { text, notes: [] };
  const notes = m[2]!.split("\n").flatMap((raw) => {
    const line = raw.trim().replace(/^[-*]\s+/, "");
    const at = /[:：]/.exec(line);
    if (!at || at.index === 0) return [];
    const path = line.slice(0, at.index).trim().replace(/^`|`$/g, "");
    return path ? [{ path, why: line.slice(at.index + 1).trim() }] : [];
  });
  return { text: (text.slice(0, m.index) + text.slice(m.index + m[0].length)).trim(), notes };
}

/** What each file's last change was for, across a conversation. */
export function changeNotes(entries: readonly SessionEntry[]): Map<string, string> {
  const why = new Map<string, string>();
  for (const e of entries) {
    if (e.kind !== "message" || !e.text?.includes("changes")) continue;
    for (const n of splitChanges(e.text).notes) if (n.why) why.set(n.path, n.why);
  }
  return why;
}
