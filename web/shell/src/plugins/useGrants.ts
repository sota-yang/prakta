import { useQueries } from "@tanstack/react-query";
import { agentPluginsQuery } from "../api/plugins";
import { useAgents } from "../api/queries";
import type { Agent, AgentPlugin } from "../api/types";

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
