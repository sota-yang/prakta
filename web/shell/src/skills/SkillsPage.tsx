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

type Kind = "all" | "owner" | "bot" | "plugin" | "idle";

const KINDS: ReadonlyArray<readonly [Kind, string, (s: Skill) => boolean]> = [
  ["all", "全部", () => true],
  ["owner", "个人创建", (s) => s.author === "owner"],
  ["bot", "Bot 创建", (s) => s.author === "bot"],
  ["plugin", "插件提供", (s) => s.author === "plugin"],
  ["idle", "未使用", (s) => !s.used_by.length],
];

/** Every skill: who wrote it, who uses it. */
export function SkillsPage() {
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
  const write = async () => {
    let made = "";
    const done = await shell.ask({
      title: "创建技能",
      fields: [
        { key: "title", title: "名称", type: "string", required: true },
        { key: "description", title: "适用场景", type: "text", required: true, placeholder: "例如：用户申请退款时" },
        { key: "text", title: "步骤", type: "text", placeholder: "1. 先……\n2. 再……" },
      ],
      confirm: "创建",
      submit: async ({ title, description, text }) => {
        ({ id: made } = await create({ title: String(title), description: String(description), text: String(text) }));
      },
    });
    if (done) go(path("skills", made));
  };
  return (
    <Page>
      <div className="page mid">
        <PluginTabs on="skills" />
        <Hero title="技能">
          <SearchBox value={typed} label="搜索技能" onChange={setTyped} />
          <Button icon="plus" onClick={() => void write()}>
            创建技能
          </Button>
        </Hero>
        <Tabs
          label="筛选技能"
          tabs={KINDS.map(([id, label, test]) => ({ id, label, count: (skills ?? []).filter(test).length }))}
          value={kind}
          onChange={setKind}
        />
        <Card empty={skills ? (q ? "没有匹配的技能" : "暂无技能") : ""}>
          {shown.map((s) => (
            <button key={s.id} type="button" className="line tr" onClick={() => go(path("skills", s.id))}>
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
                  <span className="mut">未使用</span>
                )}
              </span>
            </button>
          ))}
        </Card>
      </div>
    </Page>
  );
}
