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
import { useOpenTask } from "../api/tasks";
import type { MarketEntry, Plugin, PluginDetail } from "../api/types";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import type { Manifest } from "./manifest";
import { PluginBody } from "./PluginBody";
import { isForeign, isOwn, problemOf, stateOf } from "./state";
import { TrustNote, useConnect } from "./useConnect";

/** One plugin, here already or in the market. */
export function PluginPage({ pluginId }: { pluginId: string }) {
  const listed = usePlugins().data?.items;
  const entries = useMarketEntries();
  const plugin = listed?.find((p) => p.id === pluginId);
  const detail = usePlugin(plugin ? pluginId : null).data;
  const entry = entries.data?.items.find((e) => e.id === pluginId);
  const missing = listed && !plugin && !entry && !entries.isPending;
  return (
    <Page>
      <div className="page" key={pluginId}>
        {plugin ? <Installed plugin={{ ...plugin, ...detail }} known={!!detail} /> : entry ? <InMarket entry={entry} /> : null}
        {missing ? <p className="none pad">没有这个插件</p> : null}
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
  const toggle = useSetPluginEnabled();
  const reload = useReloadPlugin();
  const state = stateOf(plugin);
  const disconnect = async () => {
    try {
      const now = await toggle.mutateAsync({ pluginId: plugin.id, enabled: false });
      shell.toast(now?.restart_required ? "已断开，重启 Prakta 后完全停下" : "已断开，填过的设置还留着");
    } catch (error) {
      shell.failed(error, "没能断开，请重试");
    }
  };
  const again = async () => {
    try {
      const now = await reload.mutateAsync(plugin.id);
      shell.toast(stateOf(now) === "on" ? "好了" : `还是不行：${problemOf(now)}`);
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <>
      <Head icon={plugin.icon} id={plugin.id} name={plugin.name} about={plugin.desc} problem={state === "problem" ? problemOf(plugin) : null}>
        {state === "problem" ? (
          <Button size="md" kind="pri" busy={reload.isPending} onClick={() => void again()}>
            再试一次
          </Button>
        ) : null}
        {state === "off" ? (
          <Button size="md" kind="pri" busy={busy} onClick={() => void connect(plugin)}>
            连接
          </Button>
        ) : plugin.builtin ? null : (
          <Button size="md" kind="quiet" busy={toggle.isPending} onClick={() => void disconnect()}>
            断开
          </Button>
        )}
      </Head>
      {plugin.restart_required ? (
        <p className="tellbar" role="status">
          重启 Prakta 后完全生效。
        </p>
      ) : null}
      {plugin.enabled && plugin.update ? <NewVersion plugin={plugin} /> : null}
      {state === "on" && plugin.examples?.length ? (
        <Section title="可以这样说">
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
        if (!next) return shell.toast("已经是最新的");
        const agreed = await shell.ask({
          title: `更新到 ${next.version}？`,
          note: <TrustNote source="市场" gives={next.gives} note={next.note} />,
          confirm: "更新",
        });
        if (!agreed) return;
      }
      const now = await update.mutateAsync(plugin.id);
      shell.toast(now?.error ? `更新没有成功：${problemOf(now)}` : now?.restart_required ? "已更新，重启 Prakta 后生效" : "已更新");
    } catch (error) {
      shell.failed(error, "没能更新，请重试");
    }
  };
  return (
    <div className="tellbar">
      <span className="x">有新版本 {plugin.update!.version}</span>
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
      note: own ? "它的文件夹会一起删掉。" : "填过的设置会一起删掉。",
      confirm: "卸载",
      danger: true,
    });
    if (!agreed) return;
    try {
      await uninstall.mutateAsync(plugin.id);
      go("plugins", { replace: true });
      shell.toast(`已卸载 ${plugin.name}`);
    } catch (error) {
      shell.failed(error, "没能卸载，可能还在用");
    }
  };
  const change = async () => {
    const filled = await shell.ask({
      title: `让 Bot 改 ${plugin.name}`,
      fields: [{ key: "text", title: "要改什么", type: "text", required: true }],
      confirm: "交给它",
    });
    if (!filled) return;
    try {
      const task = await openTask.mutateAsync({ prompt: `改插件「${plugin.name}」（${plugin.id}）：${String(filled.text)}` });
      go(path("t", task.id));
    } catch (error) {
      shell.failed(error);
    }
  };
  const look = async () => {
    try {
      const { update } = await check.mutateAsync();
      if (!update) shell.toast("已经是最新的");
    } catch (error) {
      shell.failed(error, "没能检查更新，请重试");
    }
  };
  const read = () =>
    reload.mutateAsync(plugin.id).then(
      () => shell.toast("读过了"),
      (error: unknown) => shell.failed(error),
    );
  return (
    <Section title="这个插件">
      <Card>
        {plugin.problems?.length ? (
          <Row
            title="没能启动的原因"
            about={plugin.problems.map((p) => (
              <span key={p} className="bad mono">
                {p}
              </span>
            ))}
          />
        ) : null}
        {own ? (
          <Row title="在 Prakta 里写的" about={<span className="mono">{plugin.path}</span>}>
            <Button busy={reload.isPending} onClick={() => void read()}>
              重新读取
            </Button>
            <Button onClick={() => void change()}>让 Bot 改</Button>
          </Row>
        ) : (
          <Row title="从市场装的" about={[plugin.version, plugin.source_commit?.slice(0, 7)].filter(Boolean).join("，")}>
            <Button busy={check.isPending} onClick={() => void look()}>
              检查更新
            </Button>
          </Row>
        )}
        <Row title="清单">
          <Button kind="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "收起" : "看看"}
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
  const connect = async () => {
    const plugin = await add(entry);
    if (plugin) go(path("plugins", plugin.id), { replace: true });
  };
  return (
    <>
      <Head icon={entry.icon} id={entry.id} name={entry.name} about={entry.desc}>
        <Button size="md" kind="pri" busy={busy} disabled={entry.installed} onClick={() => void connect()}>
          {entry.installed ? "已连接" : "连接"}
        </Button>
      </Head>
      {entry.abilities?.length || entry.limits?.length ? (
        <Section title="能做什么">
          <Card>
            {entry.abilities?.map((t) => <Row key={t} title={t} />)}
            {entry.limits?.map((t) => <Row key={t} className="less" title={t} />)}
          </Card>
        </Section>
      ) : null}
      {entry.gives?.length ? (
        <Section title="带来什么" about="连接以后就有">
          <Card>
            {entry.gives.map((g, i) => (
              <Row key={i} title={g.what} about={g.detail} />
            ))}
          </Card>
        </Section>
      ) : null}
      {entry.needs_after_install?.length ? (
        <Section title="连接时要填">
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
