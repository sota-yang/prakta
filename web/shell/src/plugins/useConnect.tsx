import { useCallback, useState } from "react";
import { useConnectPlugin, useReloadPlugin } from "../api/plugins";
import { useInstallMarketEntry } from "../api/queries";
import { cjkSpace, type MarketEntry, type Plugin } from "../api/types";
import { stillHere } from "../frame/route";
import { useShell } from "../frame/shell";
import { useStartSetup } from "../setup/useStartSetup";
import { isForeign, stateOf } from "./state";

/** What running someone else's code means, and what it says it adds. */
export function TrustNote({ source, gives, note }: { source?: string | null; gives?: MarketEntry["gives"]; note?: string | null }) {
  return (
    <div className="trust">
      <p>{source ? `来源：${source}。` : ""}该插件的代码直接在 Prakta 中运行，可以读写文件、使用已保存的密钥、访问网络。请确认来源可信。</p>
      {note ? <p>{note}</p> : null}
      {gives?.length ? (
        <ul>
          {gives.map((g, i) => (
            <li key={i}>
              {g.what}
              {g.detail ? `：${g.detail}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/**
 * Turns a plugin on, or installs one from a source, after saying what foreign
 * code can do. Where it does not work yet, the main Bot takes over, beside it
 * unless the owner went on meanwhile.
 */
export function useConnect() {
  const shell = useShell();
  const check = useConnectPlugin().mutateAsync;
  const reload = useReloadPlugin().mutateAsync;
  const install = useInstallMarketEntry().mutateAsync;
  const setUp = useStartSetup();
  const [busy, setBusy] = useState(false);

  const run = useCallback(
    async (work: () => Promise<string>) => {
      const here = stillHere();
      setBusy(true);
      try {
        const id = await work();
        const { ok, plugin, account } = await check(id);
        if (ok) shell.toast(cjkSpace(account ? `已启用 ${plugin.name}，账号 ${account}` : `已启用 ${plugin.name}`));
        else {
          if (!here()) shell.toast(cjkSpace(`${plugin.name} 尚不可用，主 Bot 正在配置`));
          void setUp({ kind: "plugin", id }, here());
        }
      } catch (error) {
        shell.failed(error, "启用失败，请重试");
      } finally {
        setBusy(false);
      }
    },
    [check, setUp, shell],
  );

  const connect = useCallback(
    async (plugin: Plugin) => {
      if (isForeign(plugin) && !plugin.enabled) {
        const note = <TrustNote source={plugin.source === "market" ? "插件源" : null} />;
        if (!(await shell.ask({ title: `启用 ${plugin.name}？`, note, confirm: "启用" }))) return;
      }
      await run(async () => {
        // One that failed to start is read again first: its files or its settings may have changed.
        if (stateOf(plugin) === "problem") await reload(plugin.id);
        return plugin.id;
      });
    },
    [reload, run, shell],
  );

  const add = useCallback(
    async (entry: MarketEntry, installed: (pluginId: string) => void) => {
      const note = <TrustNote source={entry.source} gives={entry.gives} />;
      if (!(await shell.ask({ title: `安装 ${entry.name}？`, note, confirm: "安装" }))) return;
      await run(async () => {
        const { plugin } = await install(entry.id);
        installed(plugin.id);
        return plugin.id;
      });
    },
    [install, run, shell],
  );

  return { busy, connect, add };
}
