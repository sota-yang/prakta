import { useState } from "react";
import { useReloadPlugin } from "../api/plugins";
import {
  useCheckPluginUpdate,
  useMarketEntries,
  usePlugin,
  usePlugins,
  useSetPluginEnabled,
  useUninstallPlugin,
  useUpdatePlugin,
} from "../api/queries";
import { useSendingSetup } from "../api/setup";
import { useOpenTask } from "../api/tasks";
import { cjkSpace, type MarketEntry, type Plugin, type PluginDetail } from "../api/types";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { WayBack } from "../frame/WayBack";
import { useShell } from "../frame/shell";
import { setupPane } from "../setup/SetupPane";
import { useStartSetup } from "../setup/useStartSetup";
import { Button } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import type { Manifest } from "./manifest";
import { PluginBody } from "./PluginBody";
import { isForeign, isOwn, problemOf, stateOf } from "./state";
import { TrustNote, useConnect } from "./useConnect";

/** One plugin, here already or in a source. */
export function PluginPage({ pluginId }: { pluginId: string }) {
  const listed = usePlugins().data?.items;
  const entries = useMarketEntries();
  const plugin = listed?.find((p) => p.id === pluginId);
  const detail = usePlugin(plugin ? pluginId : null).data;
  const entry = entries.data?.items.find((e) => e.id === pluginId);
  const missing = listed && !plugin && !entry && !entries.isPending;
  return (
    <Page head={<WayBack to="plugins" label="插件" />} pane={plugin ? setupPane("plugin", pluginId) : null}>
      <div className="page" key={pluginId}>
        {plugin ? <Installed plugin={{ ...plugin, ...detail }} known={!!detail} /> : entry ? <InMarket entry={entry} /> : null}
        {missing ? <p className="none pad">插件不存在</p> : null}
      </div>
    </Page>
  );
}

function Head({ icon, id, name, about, problem, children }: { icon?: string; id: string; name: string; about?: string; problem?: string | null; children?: React.ReactNode }) {
  return (
    <div className="hero">
      <PluginMark icon={icon} id={id} size="xl" />
      <div className="x">
        <h1>{name}</h1>
        <span className={problem ? "hint bad" : "hint"}>{problem || about}</span>
      </div>
      {children}
    </div>
  );
}

function Installed({ plugin, known }: { plugin: PluginDetail; known: boolean }) {
  const shell = useShell();
  const { busy, connect } = useConnect();
  const setUp = useStartSetup();
  const starting = useSendingSetup({ kind: "plugin", id: plugin.id });
  const toggle = useSetPluginEnabled();
  const state = stateOf(plugin);
  const disable = async () => {
    try {
      const now = await toggle.mutateAsync({ pluginId: plugin.id, enabled: false });
      shell.toast(cjkSpace(now?.restart_required ? `已停用 ${plugin.name}，重启 Prakta 后生效` : `已停用 ${plugin.name}`));
    } catch (error) {
      shell.failed(error, "停用失败，请重试");
    }
  };
  return (
    <>
      <Head icon={plugin.icon} id={plugin.id} name={plugin.name} about={plugin.desc} problem={state === "problem" ? problemOf(plugin) : null}>
        {state === "on" ? null : (
          <Button size="md" kind="pri" busy={busy} disabled={starting} onClick={() => void connect(plugin)}>
            {state === "problem" ? "重试" : "启用"}
          </Button>
        )}
        <Button size="md" busy={starting} onClick={() => void setUp({ kind: "plugin", id: plugin.id })}>
          让主 Bot 配置
        </Button>
        {state === "off" || plugin.builtin ? null : (
          <Button size="md" kind="quiet" busy={toggle.isPending} onClick={() => void disable()}>
            停用
          </Button>
        )}
      </Head>
      {plugin.restart_required ? (
        <p className="tellbar" role="status">
          重启 Prakta 后生效
        </p>
      ) : null}
      {plugin.enabled && plugin.update ? <NewVersion plugin={plugin} /> : null}
      {state === "on" && plugin.examples?.length ? (
        <Section title="使用示例">
          <div className="tries v">
            {plugin.examples.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => {
                  shell.drafts.set("new", t);
                  go("new");
                }}
              >
                {t}
              </button>
            ))}
          </div>
        </Section>
      ) : null}
      {known ? <PluginBody manifest={plugin.manifest as unknown as Manifest} plugin={plugin} /> : null}
      {known ? <Origin plugin={plugin} /> : null}
    </>
  );
}

function NewVersion({ plugin }: { plugin: Plugin }) {
  const shell = useShell();
  const check = useCheckPluginUpdate(plugin.id);
  const update = useUpdatePlugin();
  const run = async () => {
    try {
      if (isForeign(plugin)) {
        // What the new version adds is only known once it was looked at.
        const next = plugin.update?.gives ? plugin.update : ((await check.mutateAsync()).update ?? null);
        if (!next) return shell.toast("已是最新版本");
        const agreed = await shell.ask({
          title: `更新到 ${next.version}？`,
          note: <TrustNote source="插件源" gives={next.gives} note={next.note} />,
          confirm: "更新",
        });
        if (!agreed) return;
      }
      const now = await update.mutateAsync(plugin.id);
      shell.toast(now?.error ? `更新失败：${problemOf(now)}` : now?.restart_required ? "已更新，重启 Prakta 后生效" : "已更新");
    } catch (error) {
      shell.failed(error, "更新失败，请重试");
    }
  };
  return (
    <div className="tellbar">
      <span className="x">新版本 {plugin.update!.version}</span>
      <Button busy={update.isPending || check.isPending} onClick={() => void run()}>
        更新
      </Button>
    </div>
  );
}

/** Where it comes from, and what to do with one that is not part of Prakta. */
function Origin({ plugin }: { plugin: PluginDetail }) {
  const shell = useShell();
  const check = useCheckPluginUpdate(plugin.id);
  const uninstall = useUninstallPlugin();
  const reload = useReloadPlugin();
  const openTask = useOpenTask();
  const [open, setOpen] = useState(false);
  if (!isForeign(plugin)) return null;
  const own = isOwn(plugin);
  const remove = async () => {
    const agreed = await shell.ask({
      title: `卸载 ${plugin.name}？`,
      note: own ? "插件的文件夹将一并删除。" : "插件的设置将一并删除。",
      confirm: "卸载",
      danger: true,
    });
    if (!agreed) return;
    try {
      await uninstall.mutateAsync(plugin.id);
      go("plugins", { replace: true });
      shell.toast(`已卸载 ${plugin.name}`);
    } catch (error) {
      shell.failed(error, "卸载失败，插件可能正在使用");
    }
  };
  const change = async () => {
    let opened = "";
    const done = await shell.ask({
      title: `修改 ${plugin.name}`,
      fields: [{ key: "text", title: "修改内容", type: "text", required: true }],
      confirm: "创建任务",
      submit: async ({ text }) => {
        ({ id: opened } = await openTask.mutateAsync({ prompt: `修改插件「${plugin.name}」（${plugin.id}）：${String(text)}` }));
      },
    });
    if (done) go(path("t", opened));
  };
  const look = async () => {
    try {
      const { update } = await check.mutateAsync();
      if (!update) shell.toast("已是最新版本");
    } catch (error) {
      shell.failed(error, "检查更新失败，请重试");
    }
  };
  const read = () =>
    reload.mutateAsync(plugin.id).then(
      () => shell.toast("已重新加载"),
      (error: unknown) => shell.failed(error, "加载失败，请重试"),
    );
  return (
    <Section title="来源">
      <Card>
        {plugin.problems?.length ? (
          <Row
            title="启动失败"
            about={plugin.problems.map((p) => (
              <span key={p} className="bad mono">
                {p}
              </span>
            ))}
          />
        ) : null}
        {own ? (
          <Row title="本地创建" about={<span className="mono">{plugin.path}</span>}>
            <Button busy={reload.isPending} onClick={() => void read()}>
              重新加载
            </Button>
            <Button onClick={() => void change()}>修改</Button>
          </Row>
        ) : (
          <Row title="插件源" about={[plugin.version, plugin.source_commit?.slice(0, 7)].filter(Boolean).join("，")}>
            <Button busy={check.isPending} onClick={() => void look()}>
              检查更新
            </Button>
          </Row>
        )}
        <Row title="插件清单">
          <Button kind="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "收起" : "展开"}
          </Button>
        </Row>
        {open ? <pre className="code">{JSON.stringify(plugin.manifest, null, 2)}</pre> : null}
        <Row title="卸载">
          <Button kind="danger" busy={uninstall.isPending} onClick={() => void remove()}>
            卸载
          </Button>
        </Row>
      </Card>
    </Section>
  );
}

function InMarket({ entry }: { entry: MarketEntry }) {
  const { busy, add } = useConnect();
  return (
    <>
      <Head icon={entry.icon} id={entry.id} name={entry.name} about={entry.desc}>
        <Button size="md" kind="pri" busy={busy} disabled={entry.installed} onClick={() => void add(entry, (id) => go(path("plugins", id), { replace: true }))}>
          {entry.installed ? "已安装" : "安装"}
        </Button>
      </Head>
      {entry.abilities?.length || entry.limits?.length ? (
        <Section title="功能">
          <Card>
            {entry.abilities?.map((t) => <Row key={t} title={t} />)}
            {entry.limits?.map((t) => <Row key={t} className="less" title={t} />)}
          </Card>
        </Section>
      ) : null}
      {entry.gives?.length ? (
        <Section title="提供的能力">
          <Card>
            {entry.gives.map((g, i) => (
              <Row key={i} title={g.what} about={g.detail} />
            ))}
          </Card>
        </Section>
      ) : null}
      {entry.needs_after_install?.length ? (
        <Section title="所需配置">
          <Card>
            {entry.needs_after_install.map((n) => (
              <Row key={n.label} title={n.label} />
            ))}
          </Card>
        </Section>
      ) : null}
      <Section title="来源">
        <Card>
          <Row title={entry.source} about={[entry.version, entry.source_commit?.slice(0, 7)].filter(Boolean).join("，")} />
        </Card>
      </Section>
    </>
  );
}
