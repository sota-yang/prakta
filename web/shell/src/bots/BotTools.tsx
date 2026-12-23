import { useState } from "react";
import { useAgentPlugins } from "../api/plugins";
import { useAgents, usePlugins, useSkills } from "../api/queries";
import { useSetBotSkill } from "../api/skills";
import type { Agent } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { GrantRow } from "../plugins/GrantRow";
import { SkillMark } from "../skills/marks";
import { SkillPane } from "../skills/SkillPane";
import { Button, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Section } from "../ui/rows";
import { BotFrame, botPath } from "./BotFrame";

/** Which plugins and skills one Bot has; the plugin's and the skills' pages show the same. */
export function BotTools({ bot, skillId }: { bot: Agent; skillId?: string }) {
  const shell = useShell();
  const plugins = useAgentPlugins(bot.id).data?.items;
  const installed = usePlugins().data?.items;
  const bots = useAgents().data?.items;
  const skills = useSkills().data?.items.filter((s) => s.available_to.includes(bot.id));
  const give = useSetBotSkill().mutateAsync;
  const [allPlugins, setAllPlugins] = useState(false);
  const [allSkills, setAllSkills] = useState(false);
  const used = plugins?.filter((p) => p.on) ?? [];
  const rest = plugins?.filter((p) => !p.on) ?? [];
  const has = skills?.filter((s) => s.used_by.includes(bot.id)) ?? [];
  const lacks = skills?.filter((s) => !s.used_by.includes(bot.id)) ?? [];
  return (
    <BotFrame
      bot={bot}
      tab="tools"
      pane={skillId ? { id: skillId, body: <SkillPane skillId={skillId} back={() => go(botPath(bot.id, "tools"))} /> } : null}
    >
      <Section title="插件" about="和插件页里是同一份设置" />
      <Card empty={plugins ? "还没有能给它用的插件" : ""}>
        {(allPlugins ? [...used, ...rest] : used).map((p) => (
          <GrantRow key={p.plugin_id} bot={bot} plugin={p} title={p.name} mark={<PluginMark icon={p.icon} id={p.plugin_id} size="l" />} />
        ))}
        {rest.length ? (
          <div className="row">
            <Button kind="quiet" icon={allPlugins ? undefined : "plus"} onClick={() => setAllPlugins(!allPlugins)}>
              {allPlugins ? "收起没让它用的" : `再让它用别的，还有 ${rest.length} 个`}
            </Button>
          </div>
        ) : null}
      </Card>
      <Section
        title="技能"
        about="做某类事的步骤，用到才打开"
        right={
          <Button kind="quiet" onClick={() => go("skills")}>
            全部技能
          </Button>
        }
      />
      <Card empty={skills ? "还没有" : ""}>
        {(allSkills ? [...has, ...lacks] : has).map((s) => (
          <div key={s.id} className="row plugrow">
            <button
              type="button"
              className="exp"
              aria-current={s.id === skillId || undefined}
              onClick={() => {
                go(botPath(bot.id, "tools", s.id));
                shell.pane.set(true);
              }}
            >
              <SkillMark skill={s} bots={bots} plugins={installed} />
              <span className="x">
                <span>{s.title}</span>
                <small className="el">{s.description}</small>
              </span>
            </button>
            <Switch
              on={s.used_by.includes(bot.id)}
              label={`${bot.name}会用「${s.title}」`}
              onChange={(on) => void give({ agentId: bot.id, skillId: s.id, on }).catch((e: unknown) => shell.failed(e))}
            />
          </div>
        ))}
        {lacks.length ? (
          <div className="row">
            <Button kind="quiet" icon={allSkills ? undefined : "plus"} onClick={() => setAllSkills(!allSkills)}>
              {allSkills ? "收起它不用的" : `再让它学别的，还有 ${lacks.length} 个`}
            </Button>
          </div>
        ) : null}
      </Card>
    </BotFrame>
  );
}
