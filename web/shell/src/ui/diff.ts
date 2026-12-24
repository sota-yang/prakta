import type { DiffFile, ShapeDiffFile } from "../api/types";

export interface DiffLine {
  kind: "hunk" | "add" | "remove" | "context";
  text: string;
  /** Its number on the side it exists on; none for a hunk's head. */
  line?: number;
  side?: "new" | "old";
}

export interface FileChanges {
  path: string;
  added: number;
  removed: number;
  lines: DiffLine[];
  gone?: boolean;
}

/** `@@ -84,3 +90,3 @@ async def forward():` as the line it starts at and what it is in. */
function hunkTitle(text: string): string {
  const m = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)$/.exec(text);
  return m ? `第 ${m[1]} 行起${m[2] ? `  ${m[2]}` : ""}` : text;
}

/** Numbers lines the way they stand in the file: the given numbers, else counted from the hunks' heads. */
function numbered(raw: Array<{ type: DiffLine["kind"]; text: string; old_line?: number | null; new_line?: number | null }>): DiffLine[] {
  let oldNo = 1;
  let newNo = 1;
  return raw.map((l) => {
    if (l.type === "hunk") {
      const m = /@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l.text);
      if (m) {
        oldNo = Number(m[1]);
        newNo = Number(m[2]);
      }
      return { kind: "hunk", text: hunkTitle(l.text) };
    }
    const oldLine = l.old_line ?? (l.type !== "add" ? oldNo : null);
    const newLine = l.new_line ?? (l.type !== "remove" ? newNo : null);
    if (oldLine != null) oldNo = oldLine + 1;
    if (newLine != null) newNo = newLine + 1;
    return {
      kind: l.type,
      text: /^[ +-]/.test(l.text) ? l.text.slice(1) : l.text,
      line: (newLine ?? oldLine)!,
      side: newLine != null ? "new" : "old",
    };
  });
}

export function changesOf(file: DiffFile): FileChanges {
  return {
    path: file.path,
    added: file.added ?? 0,
    removed: file.removed ?? 0,
    gone: file.status === "deleted",
    lines: numbered(file.hunks),
  };
}

/** A file of a plugin's `diff`, whose lines come as one patch. */
export function changesOfPatch(file: ShapeDiffFile): FileChanges {
  const raw = (file.patch ?? "")
    .split("\n")
    .filter((l) => l && !/^(diff --git|index |--- |\+\+\+ |\\ )/.test(l))
    .map((text) => ({
      type: (text.startsWith("@@") ? "hunk" : text[0] === "+" ? "add" : text[0] === "-" ? "remove" : "context") as DiffLine["kind"],
      text,
    }));
  return { path: file.path, added: file.additions ?? 0, removed: file.deletions ?? 0, lines: numbered(raw) };
}

/** The files of a `git show` text. */
export function changesOfText(diff: string): FileChanges[] {
  return diff
    .split(/^diff --git .*$/m)
    .slice(1)
    .map((part) => {
      const [head = "", ...hunks] = part.split(/^(?=@@ )/m);
      const name = (sign: string) => new RegExp(`^${sign} "?(?:[ab]/)?(.+?)"?$`, "m").exec(head)?.[1];
      const now = name("\\+\\+\\+");
      const gone = now === "/dev/null" || now === undefined;
      const raw = hunks.flatMap((h) =>
        h
          .replace(/\n$/, "")
          .split("\n")
          .filter((l) => !l.startsWith("\\"))
          .map((l) => ({ type: l.startsWith("@@") ? ("hunk" as const) : l[0] === "+" ? ("add" as const) : l[0] === "-" ? ("remove" as const) : ("context" as const), text: l })),
      );
      return {
        path: (gone ? name("---") : now) ?? "",
        added: raw.filter((l) => l.type === "add").length,
        removed: raw.filter((l) => l.type === "remove").length,
        gone,
        lines: numbered(raw),
      };
    })
    .filter((f) => f.lines.length > 0);
}

/** A stretch of a text that was written anew. */
export interface TextChange {
  /** The `## ` heading it stands under. */
  under: string;
  gone: string[];
  added: string[];
}

/** What changed between two texts, by whole lines; empty lines do not count. */
export function textChanges(before: string, after: string): TextChange[] {
  const linesOf = (text: string) => text.split(/\r?\n/).filter((l) => l.trim());
  const [a, b] = [linesOf(before), linesOf(after)];
  // same[i][j]: how many lines a[i..] and b[j..] have in common, in order.
  const same = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) same[i]![j] = a[i] === b[j] ? same[i + 1]![j + 1]! + 1 : Math.max(same[i + 1]![j]!, same[i]![j + 1]!);
  }
  const changes: TextChange[] = [];
  let [i, j, under, open] = [0, 0, "", null as TextChange | null];
  const heading = (line: string) => /^#+ +(.+?)\s*$/.exec(line)?.[1];
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      under = heading(a[i]!) ?? under;
      open = null;
      i += 1;
      j += 1;
      continue;
    }
    if (!open) changes.push((open = { under, gone: [], added: [] }));
    if (j >= b.length || (i < a.length && same[i + 1]![j]! >= same[i]![j + 1]!)) open.gone.push(a[i++]!);
    else open.added.push(b[j++]!);
  }
  return changes;
}
