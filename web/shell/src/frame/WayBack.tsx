import { useAgents, usePlugins } from "../api/queries";
import { Icon } from "../icons";
import { useShownViews } from "../plugins/useShownViews";
import { go, parseRoute, useRoute } from "./route";

/** Left in the top bar of a page picked from a list: back to where it was opened, else to that list. */
export function WayBack({ to, label }: { to: string; label: string }) {
  const from = useRoute().params.get("from");
  const nameOf = usePlaceName();
  return (
    <button type="button" className="back" onClick={() => go(from ?? to)}>
      <Icon name="back" />
      {from === null ? label : nameOf(from)}
    </button>
  );
}

function usePlaceName(): (address: string) => string {
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  const { views } = useShownViews();
  return (address) => {
    const { page, args } = parseRoute(address);
    const found = {
      today: "今天",
      set: "设置",
      b: bots?.find((b) => b.id === args[0])?.name,
      plugins: plugins?.find((p) => p.id === args[0])?.name,
      v: views?.find((v) => v.id === args[0])?.title,
    }[page];
    return found ?? "返回";
  };
}
