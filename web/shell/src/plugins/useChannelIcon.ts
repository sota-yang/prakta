import { useCallback } from "react";
import { useChannels, usePlugins } from "../api/queries";

/** The mark of the service behind a channel: its plugin's icon. */
export function useChannelIcon() {
  const { data: channels } = useChannels();
  const { data: plugins } = usePlugins();
  return useCallback(
    (channelId: string): string => {
      const pluginId = channels?.items.find((c) => c.id === channelId)?.plugin_id;
      return plugins?.items.find((p) => p.id === pluginId)?.icon || channelId;
    },
    [channels, plugins],
  );
}
