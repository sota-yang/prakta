import { useEffect, useRef, useState } from "react";
import { useAddMarketSource, useBindings, useMarketEntries, useMarketSources, usePlugins } from "../api/queries";
import type { MarketEntry, Plugin } from "../api/types";
import { useShell } from "../app/shellContext";
import { FeaturedPlugin, PluginTile } from "../components/Plugins";
import { Row } from "../components/Rows";
import { Button } from "../components/controls";
import { Icon } from "../icons";
import {
  CATEGORIES,
  brokenText,
  categoryOf,
  groupServices,
  leadPlugin,
  matchesQuery,
  pluginState,
  variantName,
  type PluginService,
} from "../plugins/catalog";
import { ConnectDialog, type ConnectTarget } from "./ConnectDialog";
import { MarketEntryPage, PluginPage } from "./PluginPage";

/** `#/plug`: the grid, or one plugin (`?id=`) or market entry (`?view=market&id=`). */
export function PluginsView({ params }: { params: URLSearchParams }) {
  const shell = useShell();
  const { data: installed } = usePlugins();
  const { data: market } = useMarketEntries();
  const [target, setTarget] = useState<ConnectTarget | null>(null);
  // Remounts the page after an update, so what the last check said is gone.
  const [revision, setRevision] = useState(0);
  const services = groupServices(installed?.items ?? []);
  const id = params.get("id");
  const fromMarket = params.get("view") === "market";
  const entry = fromMarket && id ? market?.items.find((m) => m.id === id) : undefined;
  const pluginId = entry?.installed ? pluginOf(entry, installed?.items ?? [])?.id : fromMarket ? undefined : id;
  const service = services.find((s) => s.plugins.some((p) => p.id === pluginId));

  const open = (patch: Record<string, string>) => shell.go("plug", new URLSearchParams(patch));
  const closed = (connected?: string) => {
    setTarget(null);
    if (!connected) return;
    setRevision((n) => n + 1);
    // From a page the connected plugin takes over; the grid stays where it was.
    if (id) open({ id: connected });
  };

  const missing = !!id && !service && !entry && !!(fromMarket ? market : installed);
  return (
    <div className="body" data-sk="plug">
      {id ? (
        <button type="button" className="backlink" onClick={() => open({})}>
          <Icon name="back" />
          插件
        </button>
      ) : null}
      {service && pluginId ? (
        <PluginPage
          key={`${pluginId}:${revision}`}
          service={service}
          pluginId={pluginId}
          onPick={(next) => open({ id: next })}
          onConnect={setTarget}
          onGone={() => open({})}
        />
      ) : entry ? (
        <MarketEntryPage entry={entry} onConnect={setTarget} />
      ) : missing ? (
        <p className="empty">找不到这个插件</p>
      ) : id ? null : (
        <PluginGrid services={services} params={params} onOpen={open} onConnect={setTarget} />
      )}
      {target ? <ConnectDialog target={target} onClose={closed} /> : null}
    </div>
  );
}

/** The plugin a market entry was installed as; its id is its own, not the entry's. */
function pluginOf(entry: MarketEntry, plugins: Plugin[]): Plugin | undefined {
  return plugins.find((p) => !p.bundled && (p.id === entry.id || (p.service || p.id) === entry.service));
}

function PluginGrid({
  services,
  params,
  onOpen,
  onConnect,
}: {
  services: PluginService[];
  params: URLSearchParams;
  onOpen: (params: Record<string, string>) => void;
  onConnect: (target: ConnectTarget) => void;
}) {
  const shell = useShell();
  const { data: market, isError } = useMarketEntries();
  const { data: bindings } = useBindings();
  const [query, setQuery] = useState("");
  const add = useRef<HTMLDivElement>(null);
  const kind = params.get("kind");
  const category = CATEGORIES.find((c) => c.kind === kind) ?? null;
  const toAdd = params.get("view") === "market";
  const loaded = !!market;
  useEffect(() => {
    if (toAdd && loaded) add.current?.scrollIntoView?.({ block: "start" });
  }, [toAdd, loaded]);

  const found = services.filter((s) => matchesQuery(query, s.name, ...s.plugins.flatMap((p) => [p.name, p.desc])));
  const state = (s: PluginService) => pluginState(leadPlugin(s));
  const unfinished = found.filter((s) => state(s) === "unconfigured");
  const connected = [...found.filter((s) => state(s) === "broken"), ...found.filter((s) => state(s) === "on")];

  const offers = [
    ...(market?.items ?? [])
      .filter((m) => !m.installed && matchesQuery(query, m.name, m.desc))
      .map((m) => ({
        key: m.id,
        icon: m.icon || m.id,
        name: m.name,
        about: m.desc,
        examples: m.examples ?? [],
        category: categoryOf(m),
        open: () => onOpen({ view: "market", id: m.id }),
        connect: () => onConnect({ kind: "install", entry: m }),
      })),
    ...found
      .filter((s) => state(s) === "off")
      .map((s) => {
        const p = s.plugins[0]!;
        return {
          key: s.id,
          icon: s.icon,
          name: s.name,
          about: p.desc,
          examples: p.examples ?? [],
          category: categoryOf(p),
          open: () => onOpen({ id: p.id }),
          connect: () => onConnect({ kind: "connect", plugin: p }),
        };
      }),
  ].filter((o) => !category || o.category === category.id);
  const featured = query.trim() ? [] : offers.filter((o) => o.examples.length > 1).slice(0, 2);
  const others = offers.filter((o) => !featured.includes(o));

  const tile = (s: PluginService) => {
    const p = leadPlugin(s);
    const status = pluginState(p);
    return (
      <PluginTile
        key={s.id}
        icon={s.icon}
        name={s.name}
        about={connectedAbout(s, (bindings?.items ?? []).filter((b) => b.enabled !== false).map((b) => b.channel))}
        problem={status === "broken" ? brokenText(p) : status === "unconfigured" ? "还有要填的" : undefined}
        action={
          status === "on"
            ? undefined
            : {
                label: status === "broken" ? "重新连接" : "继续填写",
                onClick: () => onConnect({ kind: "connect", plugin: p }),
              }
        }
        onOpen={() => onOpen({ id: p.id })}
      />
    );
  };

  return (
    <div className="page">
      <div className="pagehead">
        <h1>插件</h1>
        <span className="sp" />
        <label className="searchbox">
          <Icon name="search" />
          <input value={query} placeholder="搜索插件" aria-label="搜索插件" autoComplete="off" onChange={(e) => setQuery(e.target.value)} />
        </label>
      </div>
      {unfinished.length ? (
        <>
          <h2 className="sect">还差一步</h2>
          <div className="plugingrid">{unfinished.map(tile)}</div>
        </>
      ) : null}
      {connected.length ? (
        <>
          <h2 className="sect">
            已连接 <span className="n">{connected.length}</span>
          </h2>
          <div className="plugingrid">{connected.map(tile)}</div>
        </>
      ) : null}
      <div className="sect" ref={add}>
        <h2>可以添加</h2>
        <span className="categories" role="group" aria-label="分类">
          {[null, ...CATEGORIES].map((c) => (
            <button
              key={c?.id ?? "all"}
              type="button"
              aria-pressed={c === category}
              onClick={() =>
                shell.go("plug", new URLSearchParams(c ? { kind: c.kind } : {}), { history: "replace" })
              }
            >
              {c?.label ?? "全部"}
            </button>
          ))}
        </span>
      </div>
      {featured.length ? (
        <div className="featuredgrid">
          {featured.map((o) => (
            <FeaturedPlugin
              key={o.key}
              icon={o.icon}
              name={o.name}
              about={o.about}
              examples={o.examples}
              onOpen={o.open}
              onConnect={o.connect}
            />
          ))}
        </div>
      ) : null}
      {others.length ? (
        <div className="plugingrid wide">
          {others.map((o) => (
            <PluginTile
              key={o.key}
              icon={o.icon}
              name={o.name}
              about={o.about}
              action={{ label: "连接", onClick: o.connect }}
              onOpen={o.open}
            />
          ))}
        </div>
      ) : featured.length ? null : (
        <p className="rowsnote">
          {isError
            ? "读不到市场，检查网络后再打开这一页。"
            : !market
              ? "正在读取市场"
              : query.trim() || category
                ? "没有找到。换个词，或者选「全部」。"
                : "市场里的都连接了。"}
        </p>
      )}
      {shell.pro ? <MarketSources /> : null}
    </div>
  );
}

/** What a connected service's tile says: which of its plugins are on, how many chats, or what it does. */
function connectedAbout(s: PluginService, boundChannels: string[]): string | undefined {
  const on = s.plugins.filter((p) => pluginState(p) === "on");
  const chats = boundChannels.filter((c) => on.some((p) => p.channel === c)).length;
  const lead = on[0] ?? s.plugins[0]!;
  const parts = [
    on.length > 1 ? on.map((p) => variantName(s, p)).join("和") : chats ? null : (lead.sub ?? lead.desc),
    chats ? `${chats} 个聊天` : null,
    on.some((p) => p.update) ? "有新版本" : null,
  ];
  return parts.filter(Boolean).join("，");
}

/** Pro only: the repositories the market is read from. */
function MarketSources() {
  const shell = useShell();
  const { data } = useMarketSources();
  const add = useAddMarketSource();
  const [repo, setRepo] = useState<string | null>(null);
  return (
    <>
      <div className="sect">
        <h2>市场来源</h2>
        <span className="sp" />
        {repo === null ? (
          <Button size="sm" variant="quiet" icon="plus" onClick={() => setRepo("")}>
            添加来源
          </Button>
        ) : null}
      </div>
      <div className="rows">
        {(data?.items ?? []).map((s) => (
          <Row key={s.id} label={<span className="mono">{s.url ?? s.repo}</span>}>
            {s.entries_count ? <span className="v">{s.entries_count} 个插件</span> : null}
          </Row>
        ))}
        {repo === null ? null : (
          <form
            className="rowline"
            onSubmit={(e) => {
              e.preventDefault();
              if (!repo.trim()) return;
              add.mutate(repo.trim(), {
                onSuccess: () => {
                  setRepo(null);
                  shell.toast("已添加市场来源");
                },
                onError: () => shell.toast("没能添加，检查地址后重试"),
              });
            }}
          >
            <input
              className="input mono x"
              aria-label="仓库地址"
              placeholder="owner/repo 或 git 地址"
              value={repo}
              autoFocus
              onChange={(e) => setRepo(e.target.value)}
            />
            <Button type="submit" size="sm" disabled={add.isPending || !repo.trim()}>
              添加
            </Button>
            <Button type="button" size="sm" variant="quiet" onClick={() => setRepo(null)}>
              取消
            </Button>
          </form>
        )}
      </div>
    </>
  );
}
