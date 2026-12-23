// Finds words in rendered text and paints them. Painting uses the browser's
// highlight registry, so the text itself is never touched.

/** The first place `words` stand below `root`, across elements. */
export function findText(root: Node, words: string): Range | null {
  const wanted = words.replace(/\s+/g, "");
  if (!wanted) return null;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const at: Array<[Text, number]> = [];
  let all = "";
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node as Text).data;
    for (let i = 0; i < text.length; i += 1) {
      if (/\s/.test(text[i]!)) continue;
      all += text[i];
      at.push([node as Text, i]);
    }
  }
  const start = all.indexOf(wanted);
  if (start < 0) return null;
  const [first, from] = at[start]!;
  const [last, to] = at[start + wanted.length - 1]!;
  const range = document.createRange();
  range.setStart(first, from);
  range.setEnd(last, to + 1);
  return range;
}

type Registry = Map<string, unknown>;
const registry = (): Registry | undefined => (globalThis.CSS as unknown as { highlights?: Registry } | undefined)?.highlights;

/** Paints ranges under a name styled with `::highlight(<name>)`. */
export function paint(name: string, ranges: ReadonlyArray<Range | null>) {
  const all = registry();
  const Highlight = (globalThis as unknown as { Highlight?: new (...ranges: Range[]) => unknown }).Highlight;
  if (!all || !Highlight) return;
  const found = ranges.filter((r): r is Range => !!r);
  if (found.length) all.set(name, new Highlight(...found));
  else all.delete(name);
}

/** A line of Markdown as it reads once rendered. */
function spoken(line: string): string {
  return line
    .replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+(\[[ x]\]\s+)?|\d+[.)]\s+)/, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\*\*|__|`|\*|~~)/g, "")
    .trim();
}

/** Lines of `text` that were not in `before`, a table's cells apart. */
export function changedWords(before: string, text: string): string[] {
  const had = new Set(before.split("\n").map((l) => l.trim()));
  return text
    .split("\n")
    .filter((l) => l.trim() && !had.has(l.trim()) && !/^\s*(\|?[\s:|-]+\|?|`{3,}.*)$/.test(l))
    .flatMap((l) => (/^\s*\|.*\|\s*$/.test(l) ? l.split("|") : [l]))
    .map(spoken)
    .filter((l) => l.length > 1);
}
