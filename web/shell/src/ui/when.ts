const DAY = 86_400_000;

const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

/** Whole days since `at` in the viewer's zone: 0 is today. */
export function daysAgo(at: string, now = new Date()): number {
  return Math.round((startOf(now) - startOf(new Date(at))) / DAY);
}

export function clock(at: string): string {
  return new Date(at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

/** `14:05`, `昨天`, `周三`, `12 月 3 日`: as short as it stays clear. */
export function shortWhen(at: string | null | undefined, now = new Date()): string {
  if (!at) return "";
  const d = new Date(at);
  const days = daysAgo(at, now);
  if (days <= 0) return clock(at);
  if (days === 1) return "昨天";
  if (days < 7) return d.toLocaleDateString("zh-CN", { weekday: "short" });
  const year = d.getFullYear() === now.getFullYear() ? undefined : ("numeric" as const);
  return spaced(d.toLocaleDateString("zh-CN", { year, month: "long", day: "numeric" }));
}

/** The heading a day's rows stand under. */
export function dayName(at: string, now = new Date()): string {
  const days = daysAgo(at, now);
  if (days <= 0) return "今天";
  if (days === 1) return "昨天";
  if (days < 7) return "最近 7 天";
  if (days < 31) return "最近 30 天";
  return "更早";
}

/** `12 月 23 日，星期三` */
export function longDay(d = new Date()): string {
  return `${spaced(d.toLocaleDateString("zh-CN", { month: "long", day: "numeric" }))}，${d.toLocaleDateString("zh-CN", { weekday: "long" })}`;
}

const spaced = (text: string) => text.replace(/(\d+)(年|月|日)(?=(\d|$)?)/g, " $1 $2").replace(/\s+/g, " ").trim();
