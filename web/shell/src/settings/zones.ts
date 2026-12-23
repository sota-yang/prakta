/** The zone of the computer this page is open on. */
export const hereZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

/** `Asia/Shanghai` as `上海 GMT+8`: the place in the viewer's words where the browser knows it. */
export function zoneName(zone: string | undefined): string {
  if (!zone) return "";
  try {
    const part = (style: "longGeneric" | "shortOffset") =>
      new Intl.DateTimeFormat("zh-CN", { timeZone: zone, timeZoneName: style }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value ?? "";
    return `${part("longGeneric")} ${part("shortOffset")}`.trim();
  } catch {
    return zone;
  }
}

const OFTEN = ["Asia/Shanghai", "Asia/Tokyo", "Asia/Singapore", "Europe/London", "Europe/Berlin", "America/New_York", "America/Los_Angeles", "UTC"];

/** Every zone to choose from; `often` ones are listed, the rest found by typing. */
export function zones(chosen: string | undefined): Array<{ id: string; often: boolean }> {
  const first = new Set([hereZone(), ...(chosen ? [chosen] : []), ...OFTEN]);
  return [...new Set([...first, ...Intl.supportedValuesOf("timeZone")])].map((id) => ({ id, often: first.has(id) }));
}
