import { useQueries } from "@tanstack/react-query";
import { agentPluginsQuery, useAgentPlugins } from "../api/plugins";
import { useAgents, usePlugins } from "../api/queries";
import type { Agent, AgentPlugin } from "../api/types";
import { stateOf } from "./state";

interface Grant {
  bot: Agent;
  plugin: AgentPlugin;
}

/** What each Bot may use, for a plugin's side of it. */
export function useGrants(): (pluginId: string) => Grant[] {
  const bots = useAgents().data?.items ?? [];
  const lists = useQueries({ queries: bots.map((b) => agentPluginsQuery(b.id)) });
  return (pluginId) =>
    bots.flatMap((bot, i) => {
      const plugin = lists[i]?.data?.items.find((p) => p.plugin_id === pluginId);
      return plugin ? [{ bot, plugin }] : [];
    });
}

/** What one Bot may use of the plugins that are connected. */
export function useBotPlugins(botId: string): AgentPlugin[] | undefined {
  const granted = useAgentPlugins(botId).data?.items;
  const plugins = usePlugins().data?.items;
  if (!granted || !plugins) return undefined;
  const connected = new Set(plugins.filter((p) => stateOf(p) !== "off").map((p) => p.id));
  return granted.filter((p) => connected.has(p.plugin_id));
}
