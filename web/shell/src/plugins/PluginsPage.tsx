import type { ReactNode } from "react";
import { useAddMarketSource, useMarketEntries, useMarketSources, usePlugins } from "../api/queries";
import type { Agent, Plugin } from "../api/types";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Button } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import type { MenuAnchor } from "../ui/Menu";
import { Hero, Section } from "../ui/rows";
import { PluginTabs } from "./PluginTabs";
import { isOwn, problemOf, stateOf } from "./state";
import { useGrants } from "./useGrants";

/** What is connected, and what can be. */
export function PluginsPage() {
  const plugins = usePlugins().data?.items ?? [];
  const market = useMarketEntries().data?.items.filter((e) => !e.installed) ?? [];
  const grants = useGrants();
  const sources = useMarketMenu();
  const of = (state: ReturnType<typeof stateOf>) => plugins.filter((p) => stateOf(p) === state);
  const [broken, live] = [of("problem"), of("on")];
  const off = [...of("off")].sort((a, b) => Number(isOwn(b)) - Number(isOwn(a)));
  return (
    <Page>
      <div className="page">
        <PluginTabs on="plugins" />
        <Hero title="插件">
          <Button size="md" icon="plus" onClick={() => go("plugins/new")}>
            做一个插件
          </Button>
        </Hero>
        {broken.length ? (
          <Section title="要处理">
            <div className="pls">
              {broken.map((p) => (
                <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={problemOf(p)} bad />
              ))}
            </div>
          </Section>
        ) : null}
        {live.length ? (
          <Section title="已连接" about="右边是能用它的 Bot">
            <div className="pls">
              {live.map((p) => (
                <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={p.update ? `有新版本 ${p.update.version}` : p.desc}>
                  <Faces bots={grants(p.id).flatMap((g) => (g.plugin.on ? [g.bot] : []))} />
                </Tile>
              ))}
            </div>
          </Section>
        ) : null}
        <Section
          title="可以添加"
          right={
            <Button kind="quiet" aria-haspopup="menu" onClick={(e) => sources(e.currentTarget)}>
              从哪里找
            </Button>
          }
        >
          <div className="pls">
            {off.map((p) => (
              <Tile key={p.id} id={p.id} icon={p.icon} name={p.name} about={aboutOff(p)} />
            ))}
            {market.map((e) => (
              <Tile key={e.id} id={e.id} icon={e.icon} name={e.name} about={e.desc} />
            ))}
          </div>
        </Section>
      </div>
    </Page>
  );
}

const aboutOff = (p: Plugin) => (isOwn(p) ? `刚写好，看过再连接。${p.desc ?? ""}` : p.desc);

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
function useMarketMenu() {
  const shell = useShell();
  const sources = useMarketSources().data?.items ?? [];
  const add = useAddMarketSource().mutateAsync;
  const addOne = async () => {
    const filled = await shell.ask({
      title: "加一个来源",
      note: "放着插件的 git 仓库。",
      fields: [{ key: "repo", title: "仓库", type: "string", required: true, placeholder: "owner/repo 或 git 地址" }],
      confirm: "加上",
    });
    if (!filled) return;
    try {
      await add(String(filled.repo).trim());
      shell.toast("加上了，正在读里面有什么");
    } catch (error) {
      shell.failed(error, "没能加上，检查地址后重试");
    }
  };
  return (at: MenuAnchor) =>
    shell.menu(
      at,
      [
        ...sources.map((s) => ({ label: s.repo || s.url || s.id, detail: s.entries_count ? `${s.entries_count} 个插件` : undefined, run: () => {} })),
        ...(sources.length ? (["-"] as const) : []),
        { label: "加一个来源", icon: <Icon name="plus" />, run: () => void addOne() },
      ],
      { heading: sources.length ? "从这些仓库里找" : "还没有别的来源" },
    );
}
