/** `860`, `1.2 万`, `152 万`, `1.2 亿`: two figures say enough. */
export function tokensText(tokens: number): string {
  for (const [size, unit] of [
    [1e8, "亿"],
    [1e4, "万"],
  ] as const) {
    if (tokens >= size) {
      const n = tokens / size;
      return `${n < 10 ? Number(n.toFixed(1)) : Math.round(n).toLocaleString("zh-CN")} ${unit}`;
    }
  }
  return String(tokens);
}

/** A context length, as closely as models differ in it: `12.8 万`, `26.2 万`, `100 万`. */
export const lengthText = (tokens: number) => `${Number((tokens / 1e4).toFixed(1)).toLocaleString("zh-CN")} 万`;

const UNITS: Record<string, number> = { k: 1e3, m: 1e6, 万: 1e4 };

/** What was typed as a number of tokens: `256000`, `256K`, `1M`, `100 万`; null when nothing was. */
export function tokensOf(typed: string): number | null {
  const text = typed.replace(/[,，\s]/g, "").toLowerCase();
  if (!text) return null;
  const parts = /^(\d+(?:\.\d+)?)([km万]?)$/.exec(text);
  if (!parts) throw new Error("请填写数字，例如 256000、256K 或 1M");
  return Math.round(Number(parts[1]) * (UNITS[parts[2]!] ?? 1));
}
