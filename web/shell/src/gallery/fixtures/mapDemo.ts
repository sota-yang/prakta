// The gallery's fixture: the prototype dataset (demo-data.json) for the
// screens not yet in the app (settings, plugins, market, usage, agent files).
// The app itself and its mock mode read schemas/examples only.
import raw from "./demo-data.json";
import type { ActorRef } from "../../api/types";

/* eslint-disable @typescript-eslint/no-explicit-any -- demo fixture JSON is untyped by design */
type D = any;
/* eslint-enable @typescript-eslint/no-explicit-any */

const data = raw as D;

const AGENT_HUE: Record<string, number> = Object.fromEntries(data.agents.map((a: D) => [a.id, a.hue]));
const AGENT_ICON: Record<string, string> = Object.fromEntries(data.agents.map((a: D) => [a.id, a.icon]));
const AGENT_NAME: Record<string, string> = Object.fromEntries(data.agents.map((a: D) => [a.id, a.name]));
const WORKER_NAME: Record<string, string> = Object.fromEntries(data.workers.map((w: D) => [w.id, w.name]));

export const OWNER: ActorRef = { kind: "owner", id: "owner", name: "你" };

export function actor(id: string): ActorRef {
  if (id === "owner") return OWNER;
  if (id in WORKER_NAME) return { kind: "worker", id, name: WORKER_NAME[id] ?? id, icon: id };
  return {
    kind: "agent",
    id,
    name: AGENT_NAME[id] ?? id,
    color: AGENT_HUE[id] != null ? String(AGENT_HUE[id]) : null,
    icon: AGENT_ICON[id] ?? "person",
  };
}

export const userMd = data.owner.user_md;
export const agents = data.agents;
export const workers = data.workers;
export const machines = data.machines;
export const skills = data.skills;
export const pluginsInstalled = data.plugins_installed;
export const pluginsMarket = data.plugins_market;
export const pluginMarkets = data.plugin_markets;
export const usage = data.usage;
export const generalSettings = data.general_settings;
export const about = data.about;
export const models = data.models;
export const joinCommand = data.join_command;
