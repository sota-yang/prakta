// What the first run writes to `USER.md`: one line per question, found again
// by its label when the owner goes through the questions once more.

const LINE = (label: string) => new RegExp(`^- ${label}：.*$`, "m");

export function factOf(doc: string, label: string): string {
  return LINE(label).exec(doc)?.[0].slice(`- ${label}：`.length).trim() ?? "";
}

/** The document with this answer in place of the one before; nothing else in it changes. */
export function withFact(doc: string, label: string, answer: string): string {
  const line = `- ${label}：${answer.trim().replace(/\s*\n\s*/g, "；")}`;
  if (LINE(label).test(doc)) return doc.replace(LINE(label), () => line);
  const body = doc.trimEnd();
  if (!body) return `# 关于主人\n\n${line}\n`;
  return `${body}\n${/^- .*$/.test(body.split("\n").at(-1)!) ? "" : "\n"}${line}\n`;
}

/** `叫我小林。` is the name 小林. */
export function nameIn(said: string): string {
  return said
    .trim()
    .replace(/^(你?(就)?(可以)?叫我|我叫|叫|我是)\s*/, "")
    .replace(/(就行|就好|吧)?[。.!！]*$/, "")
    .trim();
}
