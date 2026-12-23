import type { MarketEntry, Plugin } from "../api/types";

export type Category = "chat" | "code" | "tool" | "auto";

/** The page's filters; `kind` is what a link carries (`?kind=card`). */
export const CATEGORIES: ReadonlyArray<{ id: Category; label: string; kind: Plugin["kind"] }> = [
  { id: "chat", label: "聊天", kind: "channel" },
  { id: "code", label: "写代码", kind: "worker" },
  { id: "tool", label: "工作工具", kind: "connection" },
  { id: "auto", label: "自动化", kind: "card" },
];

export function categoryOf(p: Pick<MarketEntry, "kind" | "gives" | "service">): Category {
  const direct = CATEGORIES.find((c) => c.kind === p.kind);
  if (direct) return direct.id;
  // What is left brings tools or hooks; only its declarations tell which.
  return p.service === "mcp" || p.gives?.some((g) => /MCP|工具/.test(g.what)) ? "tool" : "auto";
}

/** The plugins that connect one outside service, shown as one thing. */
export interface PluginService {
  id: string;
  name: string;
  icon: string;
  plugins: Plugin[];
}

export function groupServices(plugins: readonly Plugin[]): PluginService[] {
  const groups = new Map<string, Plugin[]>();
  for (const p of plugins) {
    const key = p.service || p.id;
    groups.set(key, [...(groups.get(key) ?? []), p]);
  }
  return [...groups].map(([id, members]) => {
    // The bundled plugin speaks for the service: its name, icon and description.
    const list = members.sort((a, b) => Number(!!b.bundled) - Number(!!a.bundled));
    const first = list[0]!;
    return { id, name: sharedName(list.map((p) => p.name)), icon: first.icon || first.id, plugins: list };
  });
}

/** 「Telegram 机器人」 and 「Telegram 本人号」 are both 「Telegram」. */
function sharedName(names: string[]): string {
  const [first = "", ...rest] = names;
  if (!rest.length) return first;
  let n = first.length;
  for (const name of rest) while (!name.startsWith(first.slice(0, n))) n--;
  const shared = first.slice(0, n).trim();
  return shared.length >= 2 ? shared : first;
}

/** What tells a plugin from the others of its service: 「机器人」, 「本人号」. */
export function variantName(service: PluginService, plugin: Plugin): string {
  return plugin.name.startsWith(service.name) ? plugin.name.slice(service.name.length).trim() || plugin.name : plugin.name;
}

export type PluginState = "off" | "broken" | "unconfigured" | "on";

export function pluginState(p: Plugin): PluginState {
  if (!p.enabled) return "off";
  if (p.error) return "broken";
  return p.needs_configuration ? "unconfigured" : "on";
}

/** The plugin that decides how a service is doing: a broken one, then an unfinished one, then a working one. */
export function leadPlugin(service: PluginService): Plugin {
  const order: PluginState[] = ["broken", "unconfigured", "on", "off"];
  return order.flatMap((state) => service.plugins.filter((p) => pluginState(p) === state))[0]!;
}

/** Why it does not work. Loader messages are for developers; the plugin's page shows them in full. */
export function brokenText(p: Plugin): string {
  return p.sub && /[\u4e00-\u9fff]/.test(p.sub) ? p.sub : "没能启动";
}

export function matchesQuery(query: string, ...texts: Array<string | null | undefined>): boolean {
  const q = query.trim().toLowerCase();
  return !q || texts.some((t) => t?.toLowerCase().includes(q));
}
