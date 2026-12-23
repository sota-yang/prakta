// The times a rule can be given in words; the server reads and writes the same.

const WEEKDAYS = "一二三四五六日";

export const DAYS: string[] = ["每天", "工作日", ...[...WEEKDAYS].map((d) => `每周${d}`)];
export const MONTH_DAYS: string[] = Array.from({ length: 31 }, (_, i) => `每月 ${i + 1} 日`);

/** `每天 08:30` as its day and its time; null for a time said another way. */
export function readWhen(when: string | null | undefined): { day: string; time: string } | null {
  const m = /^(.+?) (\d{2}:\d{2})$/.exec(when ?? "");
  return m && (DAYS.includes(m[1]!) || MONTH_DAYS.includes(m[1]!)) ? { day: m[1]!, time: m[2]! } : null;
}
