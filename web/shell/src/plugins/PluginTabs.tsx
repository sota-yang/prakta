import { go } from "../frame/route";
import { Tabs } from "../ui/rows";

/** Plugins and skills are two lists of one place. */
export function PluginTabs({ on }: { on: "plugins" | "skills" }) {
  return (
    <Tabs
      className="top"
      label="插件和技能"
      tabs={[
        { id: "plugins", label: "插件" },
        { id: "skills", label: "技能" },
      ]}
      value={on}
      onChange={(id) => go(id)}
    />
  );
}
