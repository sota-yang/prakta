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
