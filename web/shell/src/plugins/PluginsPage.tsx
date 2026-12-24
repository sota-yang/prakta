import type { ReactNode } from "react";
import { useAddMarketSource, useMarketEntries, useMarketSources, usePlugins, useSkills } from "../api/queries";
import type { Agent } from "../api/types";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { SkillRows } from "../skills/SkillRows";
import { useWriteSkill } from "../skills/useWriteSkill";
import { Button } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import type { MenuAnchor } from "../ui/Menu";
import { Card, Hero, Section } from "../ui/rows";
import { isOwn, problemOf, stateOf } from "./state";
import { useGrants } from "./useGrants";

/** What is in use, what can be, and what Prakta comes with; skills written here stand among them, a plugin's own on its page. */
export function PluginsPage() {
  const plugins = usePlugins().data?.items ?? [];
  const market = useMarketEntries().data?.items.filter((e) => !e.installed) ?? [];
  const grants = useGrants();
  const sources = useSourcesMenu();
  const shell = useShell();
  const skills = useSkills().data?.items ?? [];
  const writeSkill = useWriteSkill();
  const written = skills.filter((s) => s.author === "owner" || s.author === "bot");
  const ours = skills.filter((s) => s.author === "prakta");
  const make = (at: MenuAnchor) =>
    shell.menu(at, [
      { label: "插件", detail: "接入服务，或增加页面和操作", run: () => go("plugins/new") },
      { label: "技能", detail: "一类工作的步骤说明", run: () => void writeSkill() },
    ]);
  const broken = plugins.filter((p) => stateOf(p) === "problem");
  const added = plugins.filter((p) => !p.included);
  const live = added.filter((p) => stateOf(p) === "on");
  const off = added.filter((p) => stateOf(p) === "off").sort((a, b) => Number(isOwn(b)) - Number(isOwn(a)));
  const included = plugins.filter((p) => p.included && stateOf(p) !== "problem");
  return (
    <Page>
      <div className="page">
        <Hero title="插件">
          <Button size="md" icon="plus" aria-haspopup="menu" onClick={(e) => make(e.currentTarget)}>
            创建
          </Button>
        </Hero>
        {broken.length ? (
          <Section title="异常">
            <div className="pls">
              {broken.map((p) => (
                <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={problemOf(p)} bad />
              ))}
            </div>
          </Section>
        ) : null}
        {live.length ? (
          <Section title="已启用">
            <div className="pls">
              {live.map((p) => (
                <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={p.update ? `新版本 ${p.update.version}` : p.desc}>
                  <Faces bots={grants(p.id).flatMap((g) => (g.plugin.on ? [g.bot] : []))} />
                </Tile>
              ))}
            </div>
          </Section>
        ) : null}
        {written.length ? (
          <Section title="技能">
            <Card>
              <SkillRows skills={written} />
            </Card>
          </Section>
        ) : null}
        <Section
          title="可添加"
          right={
            <Button kind="quiet" aria-haspopup="menu" onClick={(e) => sources(e.currentTarget)}>
              插件源
            </Button>
          }
        >
          <div className="pls">
            {off.map((p) => (
              <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={p.desc}>
                {isOwn(p) ? <span className="mut">本地创建</span> : null}
              </Tile>
            ))}
            {market.map((e) => (
              <Tile key={e.id} id={e.id} icon={e.icon} name={e.name} about={e.desc} />
            ))}
          </div>
        </Section>
        {included.length || ours.length ? (
          <Section title="内置">
            <Card>
              <SkillRows skills={ours} />
              {included.map((p) => (
                <button key={p.id} type="button" className="line tr" onClick={() => go(path("plugins", p.id))}>
                  <PluginMark icon={p.icon} id={p.id} size="l" />
                  <span className="x">
                    <span className="el">{p.name}</span>
                    <small className="el">{p.desc}</small>
                  </span>
                  <span className="mut">{stateOf(p) === "on" ? "" : p.enabled ? "未配置" : "未启用"}</span>
                </button>
              ))}
            </Card>
          </Section>
        ) : null}
      </div>
    </Page>
  );
}

function Tile({ id, icon, name, about, bad, children }: { id: string; icon?: string; name: string; about?: string; bad?: boolean; children?: ReactNode }) {
  return (
    <button type="button" className="pl" onClick={() => go(path("plugins", id))}>
      <PluginMark icon={icon} id={id} size="m" />
      <span className="x">
        <b>{name}</b>
        <small className={bad ? "bad" : undefined}>{about}</small>
      </span>
      {children}
    </button>
  );
}

const FACES = 3;

function Faces({ bots }: { bots: Agent[] }) {
  // One more face takes no more room than saying there is one more.
  const shown = bots.length > FACES + 1 ? bots.slice(0, FACES) : bots;
  return (
    <span className="who" title={bots.map((b) => b.name).join("、")}>
      {shown.map((b) => (
        <BotMark key={b.id} bot={b} />
      ))}
      {bots.length > shown.length ? <span className="mut">+{bots.length - shown.length}</span> : null}
    </span>
  );
}

/** The repositories the list of plugins to add is read from. */
function useSourcesMenu() {
  const shell = useShell();
  const sources = useMarketSources().data?.items ?? [];
  const add = useAddMarketSource().mutateAsync;
  const addOne = () =>
    void shell.ask({
      title: "添加插件源",
      fields: [{ key: "repo", title: "Git 仓库", type: "string", required: true, placeholder: "owner/repo 或 Git 地址" }],
      confirm: "添加",
      failed: "添加失败，请检查地址后重试",
      submit: async ({ repo }) => {
        await add(String(repo).trim());
        shell.toast("已添加插件源");
      },
    });
  return (at: MenuAnchor) =>
    shell.menu(at, [
      ...sources.map((s) => ({ label: s.repo || s.url || s.id, detail: s.entries_count ? `${s.entries_count} 个插件` : undefined, run: () => {} })),
      ...(sources.length ? (["-"] as const) : []),
      { label: "添加插件源", icon: <Icon name="plus" />, run: addOne },
    ]);
}
