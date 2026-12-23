import type { ViewKey } from "./router";

/** Where a server search hit (`SearchItem.action`) leads in the shell. */
export type SearchTarget =
  | { kind: "session"; id: string }
  /** An ask hit names only the ask; its conversation is looked up on pick. */
  | { kind: "ask"; id: string }
  | { kind: "view"; key: ViewKey; params?: Record<string, string> };

/** The server's settings page keys (`SETTINGS_PAGES`) as the settings tab's page ids. */
const SETTINGS_PAGE: Record<string, string> = {
  general: "gen",
  models: "model",
  machines: "mach",
  appearance: "look",
  skills: "skill",
  about: "about",
};

/** The server's palette actions (`ACTIONS`) as centre tabs. */
const ACTION_VIEW: Record<string, ViewKey> = {
  "new-session": "new",
  "open-overview": "home",
  "open-settings": "set",
  "open-plugins": "plug",
};

/** What the shell calls the groups the server names in its own words. */
export const HIT_GROUP: Record<string, string> = { ask: "需要你", agent: "助手", worker: "助手", action: "动作" };

/** One string per destination, shared by local palette rows and server hits. */
export function targetId(t: SearchTarget): string {
  if (t.kind !== "view") return `${t.kind}:${t.id}`;
  const params = t.params ? new URLSearchParams(t.params).toString() : "";
  return `view:${t.key}${params ? `?${params}` : ""}`;
}

export interface SearchLookups {
  /** The agent's own conversation, if it has one. */
  agentDm: (agentId: string) => string | undefined;
  /** The plugin bringing a worker, if known. */
  workerPlugin: (workerId: string) => string | undefined;
}

/** The destination of one hit, or null when the shell has none for it (the hit is not shown). */
export function searchTarget(action: string | undefined, lookups: SearchLookups): SearchTarget | null {
  if (!action) return null;
  const sep = action.indexOf(":");
  if (sep < 0) {
    const key = ACTION_VIEW[action];
    return key ? { kind: "view", key } : null;
  }
  const kind = action.slice(0, sep);
  const id = action.slice(sep + 1);
  if (!id) return null;
  switch (kind) {
    case "session":
      return { kind: "session", id };
    case "ask":
      return { kind: "ask", id };
    case "agent": {
      const dm = lookups.agentDm(id);
      return dm ? { kind: "session", id: dm } : null;
    }
    case "worker": {
      const plugin = lookups.workerPlugin(id);
      return plugin ? { kind: "view", key: "plug", params: { view: "mine", id: plugin } } : null;
    }
    case "plugin":
      return { kind: "view", key: "plug", params: { view: "mine", id } };
    case "market":
      return { kind: "view", key: "plug", params: { view: "market", id } };
    case "settings": {
      const page = SETTINGS_PAGE[id];
      return page ? { kind: "view", key: "set", params: { page } } : null;
    }
    default:
      return null;
  }
}
