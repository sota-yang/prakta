import { useState } from "react";
import { useAgents, usePlugins, useSkills } from "../api/queries";
import { useSetBotSkill } from "../api/skills";
import type { Agent } from "../api/types";
import { fromHere, go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { GrantRow } from "../plugins/GrantRow";
import { useBotPlugins } from "../plugins/useGrants";
import { SkillMark } from "../skills/marks";
import { Button, IconButton, Switch } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Section } from "../ui/rows";
import { BotFrame } from "./BotFrame";

/** Which plugins and skills one Bot has; the plugin's and the skills' pages show the same. */
export function BotTools({ bot }: { bot: Agent }) {
  const shell = useShell();
  const plugins = useBotPlugins(bot.id);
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
    <BotFrame bot={bot} tab="tools">
      <Section
        title="插件"
        right={
          <Button kind="quiet" onClick={() => go("plugins")}>
            全部插件
          </Button>
        }
      />
      <Card empty={plugins ? "暂无插件" : ""}>
        {(allPlugins ? [...used, ...rest] : used).map((p) => (
          <GrantRow key={p.plugin_id} bot={bot} plugin={p} title={p.name} mark={<PluginMark icon={p.icon} id={p.plugin_id} size="l" />}>
            <IconButton icon="sliders" label={`${p.name} 的设置`} onClick={() => go(fromHere(path("plugins", p.plugin_id)))} />
          </GrantRow>
        ))}
        {rest.length ? (
          <div className="row">
            <Button kind="quiet" icon={allPlugins ? undefined : "plus"} onClick={() => setAllPlugins(!allPlugins)}>
              {allPlugins ? "收起" : `添加插件（${rest.length}）`}
            </Button>
          </div>
        ) : null}
      </Card>
      <Section
        title="技能"
        right={
          <Button kind="quiet" onClick={() => go("skills")}>
            全部技能
          </Button>
        }
      />
      <Card empty={skills ? "暂无技能" : ""}>
        {(allSkills ? [...has, ...lacks] : has).map((s) => (
          <div key={s.id} className="row plugrow">
            <button type="button" className="exp" onClick={() => go(fromHere(path("skills", s.id)))}>
              <SkillMark skill={s} bots={bots} plugins={installed} />
              <span className="x">
                <span>{s.title}</span>
                <small className="el">{s.description}</small>
              </span>
            </button>
            <Switch
              on={s.used_by.includes(bot.id)}
              label={`${bot.name}使用「${s.title}」`}
              onChange={(on) => void give({ agentId: bot.id, skillId: s.id, on }).catch((e: unknown) => shell.failed(e))}
            />
          </div>
        ))}
        {lacks.length ? (
          <div className="row">
            <Button kind="quiet" icon={allSkills ? undefined : "plus"} onClick={() => setAllSkills(!allSkills)}>
              {allSkills ? "收起" : `添加技能（${lacks.length}）`}
            </Button>
          </div>
        ) : null}
      </Card>
    </BotFrame>
  );
}
