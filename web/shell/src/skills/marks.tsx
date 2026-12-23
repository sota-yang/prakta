import type { Agent, Plugin, Skill } from "../api/types";
import { BotMark, Logo, PluginMark } from "../ui/marks";
import { Icon } from "../icons";
import { cjkSpace } from "../api/types";

/** Who wrote a skill. */
export function authorOf(skill: Skill, bots: readonly Agent[] = [], plugins: readonly Plugin[] = []): string {
  switch (skill.author) {
    case "owner":
      return "你写的";
    case "prakta":
      return "Prakta 自带";
    case "bot":
      return cjkSpace(`${bots.find((b) => b.id === skill.owner_agent_id)?.name ?? "Bot"}自己写的`);
    case "plugin":
      return cjkSpace(`${plugins.find((p) => p.id === skill.plugin_id)?.name ?? skill.plugin_id}插件带的`);
  }
}

export function SkillMark({ skill, bots, plugins }: { skill: Skill; bots?: readonly Agent[]; plugins?: readonly Plugin[] }) {
  if (skill.author === "prakta") return <Logo size="s" />;
  if (skill.author === "bot") return <BotMark bot={bots?.find((b) => b.id === skill.owner_agent_id)} size="l" />;
  if (skill.author === "plugin") return <PluginMark icon={plugins?.find((p) => p.id === skill.plugin_id)?.icon} id={skill.plugin_id!} size="l" />;
  return (
    <span className="av l you" aria-hidden="true">
      <Icon name="person" />
    </span>
  );
}
