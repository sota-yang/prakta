import { useState } from "react";
import { useAgents, usePlugins, useSkills } from "../api/queries";
import { useCreateSkill } from "../api/skills";
import type { Skill } from "../api/types";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { PluginTabs } from "../plugins/PluginTabs";
import { Button, SearchBox } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Hero, Tabs } from "../ui/rows";
import { authorOf, SkillMark } from "./marks";
import { SkillPane } from "./SkillPane";

type Kind = "all" | "owner" | "bot" | "plugin" | "idle";

const KINDS: ReadonlyArray<readonly [Kind, string, (s: Skill) => boolean]> = [
  ["all", "全部", () => true],
  ["owner", "你写的", (s) => s.author === "owner"],
  ["bot", "Bot 自己写的", (s) => s.author === "bot"],
  ["plugin", "插件带的", (s) => s.author === "plugin"],
  ["idle", "没人在用", (s) => !s.used_by.length],
];

/** Every skill: who wrote it, who uses it. */
export function SkillsPage({ skillId }: { skillId?: string }) {
  const shell = useShell();
  const skills = useSkills().data?.items;
  const bots = useAgents().data?.items;
  const plugins = usePlugins().data?.items;
  const create = useCreateSkill().mutateAsync;
  const [kind, setKind] = useState<Kind>("all");
  const [typed, setTyped] = useState("");
  const q = typed.trim().toLowerCase();
  const fits = KINDS.find(([id]) => id === kind)![2];
  const shown = (skills ?? []).filter((s) => fits(s) && (!q || `${s.title} ${s.name} ${s.description ?? ""}`.toLowerCase().includes(q)));
  const open = (id: string) => {
    go(path("skills", id));
    shell.pane.set(true);
  };
  const write = async () => {
    let made = "";
    const done = await shell.ask({
      title: "写一个技能",
      note: "Bot 平时只看「什么时候用」，用得上才打开步骤。",
      fields: [
        { key: "title", title: "名字", type: "string", required: true },
        { key: "description", title: "什么时候用", type: "text", required: true, placeholder: "比如：有人要退款时用" },
        { key: "text", title: "步骤", type: "text", placeholder: "1. 先……\n2. 再……" },
      ],
      confirm: "写好了",
      submit: async ({ title, description, text }) => {
        ({ id: made } = await create({ title: String(title), description: String(description), text: String(text) }));
      },
    });
    if (done) open(made);
  };
  return (
    <Page pane={skillId ? { id: skillId, body: <SkillPane skillId={skillId} back={() => go("skills")} /> } : null}>
      <div className="page mid">
        <PluginTabs on="skills" />
        <Hero title="技能" about="做某类事的步骤，Bot 用到才打开">
          <SearchBox value={typed} label="搜技能" onChange={setTyped} />
          <Button icon="plus" onClick={() => void write()}>
            写一个
          </Button>
        </Hero>
        <Tabs
          label="哪些技能"
          tabs={KINDS.map(([id, label, test]) => ({ id, label, count: (skills ?? []).filter(test).length }))}
          value={kind}
          onChange={setKind}
        />
        <Card empty={skills ? (q ? "没有找到" : "还没有") : ""}>
          {shown.map((s) => (
            <button key={s.id} type="button" className="line tr" aria-current={s.id === skillId || undefined} onClick={() => open(s.id)}>
              <SkillMark skill={s} bots={bots} plugins={plugins} />
              <span className="x">
                <span className="el">{s.title}</span>
                <small className="el">{s.description}</small>
              </span>
              <span className="mut pj">{authorOf(s, bots, plugins)}</span>
              <span className="who">
                {bots && s.used_by.length === bots.length ? (
                  <span className="mut">所有 Bot</span>
                ) : s.used_by.length ? (
                  bots?.filter((b) => s.used_by.includes(b.id)).map((b) => <BotMark key={b.id} bot={b} />)
                ) : (
                  <span className="mut">没人用</span>
                )}
              </span>
            </button>
          ))}
        </Card>
      </div>
    </Page>
  );
}
