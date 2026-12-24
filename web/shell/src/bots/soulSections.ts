// A Bot's instructions are one Markdown file; the page shows it by its
// `## ` headings and puts the same text back together.

export interface SoulSection {
  /** Its heading; empty for words before the first one. */
  title: string;
  text: string;
}

/** Who the owner is to this Bot, when that differs from `USER.md`. */
export const OWNER_SECTION = "主人在你这里的身份（和 USER.md 不一样时以这里为准）";

export function readSections(body: string): SoulSection[] {
  const sections: SoulSection[] = [{ title: "", text: "" }];
  let fence = "";
  for (const line of body.replace(/\r\n/g, "\n").split("\n")) {
    const mark = /^(`{3,}|~{3,})/.exec(line)?.[1];
    if (mark) fence = !fence ? mark : mark.startsWith(fence) ? "" : fence;
    const heading = !fence && !mark ? /^## +(.+?)\s*$/.exec(line) : null;
    if (heading) sections.push({ title: heading[1]!, text: "" });
    else sections[sections.length - 1]!.text += `${line}\n`;
  }
  return sections.map((s) => ({ ...s, text: s.text.trim() })).filter((s) => s.title || s.text);
}

/** What a section keeps of the words typed into it: a heading in them starts a section of its own. */
export function ownWords(typed: string): string {
  const first = readSections(typed)[0];
  return first && !first.title ? first.text : "";
}

export function writeSections(sections: readonly SoulSection[]): string {
  return `${sections.map((s) => [s.title ? `## ${s.title}` : "", s.text.trim()].filter(Boolean).join("\n")).join("\n\n")}\n`;
}

/** The body with one section's words replaced; gone when they are empty and `drop` is set. */
export function withSection(body: string, title: string, text: string, { drop = false } = {}): string {
  const sections = readSections(body);
  const at = sections.findIndex((s) => s.title === title);
  if (at < 0) return text.trim() ? writeSections([...sections, { title, text }]) : body;
  if (drop && !text.trim()) return writeSections(sections.filter((_, i) => i !== at));
  return writeSections(sections.map((s, i) => (i === at ? { title, text } : s)));
}
