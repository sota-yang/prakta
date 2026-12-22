import { useState } from "react";
import { Icon, type IconName } from "../icons";
import type { ActorRef } from "../api/types";
import { Aic } from "./Avatar";
import { Button, Picker, Toggle } from "./controls";
import { SettingsRow, Group } from "./Settings";

export interface PluginSectionRow {
  label: string;
  value?: string;
  status?: string;
  ok?: boolean;
  error?: boolean;
}

export interface PluginCapability {
  what: string;
  detail?: string;
}

export interface PluginModel {
  id: string;
  kind: string;
  icon: string;
  name: string;
  sub?: string;
  desc?: string;
  bundled?: boolean;
  builtin?: boolean;
  enabled: boolean;
  error?: boolean;
  update?: string;
  updateNote?: string;
  version?: string;
  source?: string;
  commit?: string;
  restartRequired?: boolean;
  needsConfiguration?: boolean;
  channel?: string;
  capabilities?: PluginCapability[];
  sections?: Array<{ title: string; rows: PluginSectionRow[] }>;
  engine?: ActorRef;
  engineModel?: string;
  engineEffort?: string;
}

/** Explicit consent for third-party code; this is local UI state, not a grant. */
export function TrustDialog({
  name,
  action,
  capabilities,
  busy,
  onCancel,
  onConfirm,
}: {
  name: string;
  action: "install" | "update" | "enable";
  capabilities: PluginCapability[];
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const actionLabel = action === "install" ? "安装" : action === "update" ? "更新" : "开启";
  return (
    <div className="ptrust-backdrop">
      <section className="ptrust" role="dialog" aria-modal="true" aria-label={`信任并${actionLabel} ${name}`}>
        <h2>信任「{name}」吗？</h2>
        <p className="ptrust-warn">
          第三方插件代码会在 Prakta 服务进程内运行，等同 owner 本人的完整访问：
          可以读写 owner 的文件、使用 owner 的 secret，并通过网络访问。Prakta
          没有沙箱，也没有独立的权限范围。
        </p>
        <p>
          {action === "install"
            ? "安装后，代码可能按清单立即启用。"
            : action === "update"
              ? "这次更新会下载并运行新版本的代码。"
              : "开启后，插件代码和它声明的连接会立即运行。"}
        </p>
        <div className="ptrust-caps">
          <b>清单声明的能力</b>
          {capabilities.length ? (
            <ul>
              {capabilities.map((c, i) => (
                <li key={`${c.what}-${i}`}>
                  <span>{c.what}</span>
                  {c.detail ? <span className="mono">{c.detail}</span> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="d">清单没有声明渠道、Agent、MCP、面板、任务、设置或 secret；代码仍有上述完整访问能力。</p>
          )}
        </div>
        <div className="grp acts ptrust-actions">
          <Button variant="pri" disabled={busy} onClick={onConfirm}>
            {busy ? "处理中…" : `信任并${actionLabel}`}
          </Button>
          <Button variant="quiet" disabled={busy} onClick={onCancel}>
            取消
          </Button>
        </div>
      </section>
    </div>
  );
}

/** Plugin nav/search column (`.setnav` with `.pq`, grouped rows). */
export function PluginNav({
  plugins,
  marketMatches,
  query,
  onQuery,
  selectedId,
  view,
  marketCount,
  onSelect,
  onOpenMarket,
  onMarket,
}: {
  plugins: PluginModel[];
  marketMatches: PluginModel[];
  query: string;
  onQuery: (q: string) => void;
  selectedId?: string;
  view: "mine" | "market";
  marketCount: number;
  onSelect: (id: string) => void;
  /** A 市场里的 search row: the market entry's detail. */
  onOpenMarket: (id: string) => void;
  onMarket: () => void;
}) {
  const q = query.trim().toLowerCase();
  const mine = plugins.filter((p) => !q || (p.name + p.kind + (p.desc ?? "") + (p.sub ?? "")).toLowerCase().includes(q));
  const more = q ? marketMatches : [];
  // Group label repeats whenever the kind changes (prototype push-order groups).
  const groupKinds = mine.map((p) => p.kind);
  return (
    <div className="setnav">
      <label className="pq">
        <Icon name="search" />
        <input
          value={query}
          placeholder="搜索已安装和市场中的插件"
          autoComplete="off"
          onChange={(e) => onQuery(e.target.value)}
          onCompositionEnd={(e) => onQuery((e.target as HTMLInputElement).value)}
        />
      </label>
      {mine.map((p, i) => {
        const showGroup = i === 0 || groupKinds[i - 1] !== p.kind;
        return (
          <PluginNavRow
            key={p.id}
            p={p}
            showGroup={showGroup}
            active={view === "mine" && selectedId === p.id}
            onClick={() => onSelect(p.id)}
          />
        );
      })}
      {more.length ? <div className="sec">市场里的</div> : null}
      {more.map((m) => (
        <button
          key={m.id}
          type="button"
          className={`row mk${view === "market" && selectedId === m.id ? " on" : ""}`}
          onClick={() => onOpenMarket(m.id)}
        >
          <Icon name={(m.icon as IconName) || "dot"} />
          <span className="nm">
            {m.name}
            <span className="sub">{m.desc}</span>
          </span>
        </button>
      ))}
      {q && !mine.length && !more.length ? <div className="pnone">未找到「{query}」</div> : null}
      <button
        type="button"
        className={`row mktgo${view === "market" && !selectedId ? " on" : ""}`}
        onClick={onMarket}
      >
        <Icon name="plus" />
        <span className="nm">市场</span>
        <span className="rt">{marketCount} 个没装</span>
      </button>
    </div>
  );
}

function PluginNavRow({
  p,
  showGroup,
  active,
  onClick,
}: {
  p: PluginModel;
  showGroup: boolean;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <>
      {showGroup ? <div className="sec">{p.kind}</div> : null}
      <button type="button" className={`row${active ? " on" : ""}`} onClick={onClick}>
        <Icon name={(p.icon as IconName) || "dot"} />
        <span className="nm">{p.name}</span>
        <span className="rt">
          {p.error ? (
            <span className="st err" />
          ) : p.update ? (
            <span className="st upd" title="有新版本" />
          ) : p.enabled === false ? (
            "未启用"
          ) : p.needsConfiguration ? (
            "未配置"
          ) : null}
        </span>
      </button>
    </>
  );
}

/** Headline status of a plugin: what the owner sees first on its page. */
function pluginState(p: PluginModel): { text: string; tone: "ok" | "off" | "err" | "idle" } {
  if (p.error) return { text: "出错", tone: "err" };
  if (!p.enabled) return { text: "已关闭", tone: "off" };
  if (p.needsConfiguration) return { text: "未配置", tone: "idle" };
  return { text: "已开启", tone: "ok" };
}

/**
 * Plugin detail page (`.pg`): header with icon/name/state, a main column for
 * what the owner does (routing, defaults, installs, settings) and a side
 * column for what it brings and where it came from.
 */
export function PluginPage({
  p,
  settings,
  schedules,
  confirmUninstall,
  onToggle,
  onUpdate,
  onUninstall,
  onCheck,
  checking,
  checkNote,
  routing,
  installs,
  onModel,
  onEffort,
}: {
  p: PluginModel;
  /** The generated settings form, rendered under the main column. */
  settings?: React.ReactNode;
  /** Schedules this plugin owns, under settings. */
  schedules?: React.ReactNode;
  confirmUninstall?: boolean;
  onToggle?: (on: boolean) => void;
  onUpdate?: () => void;
  onUninstall?: () => void;
  onCheck?: () => void;
  checking?: boolean;
  /** What the last 检查更新 found, beside the button. */
  checkNote?: string;
  /** Who incoming messages go to (channel plugins), right under the header. */
  routing?: React.ReactNode;
  /** The worker on each machine (worker plugins). */
  installs?: React.ReactNode;
  /** Absent when the worker offers no model to pick. */
  onModel?: (el: HTMLElement) => void;
  onEffort?: (el: HTMLElement) => void;
}) {
  const state = pluginState(p);
  const caps = p.capabilities ?? [];
  return (
    <div className="pg pg2">
      <div className="pgh">
        {p.engine ? <Aic actor={p.engine} /> : <span className="aic"><Icon name={(p.icon as IconName) || "dot"} /></span>}
        <div className="pghi">
          <h1>
            {p.name}
            {p.bundled ? <span className="tagp">自带</span> : null}
            {p.builtin ? <span className="tagp">内置</span> : null}
          </h1>
          <p className="pgdesc">
            <span className="pgkind">{p.kind}</span>
            {p.desc ? <span> · {p.desc}</span> : null}
          </p>
          {p.sub ? <p className={p.error ? "perr" : "d"}>{p.sub}</p> : null}
        </div>
        <div className="pgstate">
          <span className={`pstate ${state.tone}`}>
            <i />
            {state.text}
          </span>
          {!p.builtin ? <Toggle on={p.enabled} onChange={onToggle} label="开关" /> : null}
        </div>
      </div>

      {p.update ? (
        <div className="updbar">
          <span>
            有新版本 <span className="mono">{p.update}</span>
            {p.updateNote ? `：${p.updateNote}` : "（无更新说明）"}
          </span>
          <span className="sp" />
          <Button variant="pri" onClick={onUpdate}>
            更新
          </Button>
        </div>
      ) : null}

      {p.restartRequired ? (
        <div className="ptrust-restart" role="status">
          插件的内存状态或 Bot 的工具已变化；重启 Prakta 服务后完全生效。
        </div>
      ) : null}

      <div className="pggrid">
        <div className="pgmain">
          {routing}

          {p.engine ? (
            <Group title="默认">
              <SettingsRow label="模型">
                <Picker
                  selected
                  disabled={!onModel}
                  title={onModel ? undefined : "该 Agent 未提供其他模型"}
                  onClick={(e) => onModel?.(e.currentTarget)}
                >
                  <span className="mono">{p.engineModel}</span>
                </Picker>
              </SettingsRow>
              {p.engineEffort ? (
                <SettingsRow label="强度">
                  <Picker selected onClick={(e) => onEffort?.(e.currentTarget)}>
                    {p.engineEffort}
                  </Picker>
                </SettingsRow>
              ) : null}
            </Group>
          ) : null}

          {installs}

          {p.sections?.map((sec, si) => (
            <Group key={si} title={sec.title}>
              {sec.rows.map((r, ri) => (
                <SettingsRow
                  key={ri}
                  kv
                  label={r.label}
                  value={r.value}
                  status={r.status ? { text: r.status, ok: r.ok, error: r.error } : undefined}
                />
              ))}
            </Group>
          ))}

          {settings}
          {schedules}
        </div>

        <aside className="pgside">
          <section className="pgcard">
            <h4>提供的能力</h4>
            {caps.length ? (
              <ul className="pgcaps">
                {caps.map((c, i) => (
                  <li key={`${c.what}-${i}`}>
                    <span>{c.what}</span>
                    {c.detail ? <span className="mono">{c.detail}</span> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="d">清单没有声明额外能力。</p>
            )}
          </section>

          <section className="pgcard">
            <h4>发行信息</h4>
            <dl className="pgmeta">
              {p.bundled ? (
                <>
                  <dt>版本</dt>
                  <dd>随 Prakta 升级</dd>
                </>
              ) : (
                <>
                  <dt>版本</dt>
                  <dd className="mono">{p.version}</dd>
                </>
              )}
              {!p.bundled ? (
                <>
                  <dt>来源</dt>
                  <dd className="mono">{p.source ?? "prakta-plugins"}</dd>
                </>
              ) : null}
              {p.commit ? (
                <>
                  <dt>提交</dt>
                  <dd className="mono">{p.commit}</dd>
                </>
              ) : null}
              <dt>ID</dt>
              <dd className="mono">{p.id}</dd>
            </dl>
          </section>

          {!p.builtin && !p.bundled ? (
            <div className="pgacts">
              <Button onClick={onCheck} disabled={checking}>
                {checking ? "检查中…" : "检查更新"}
              </Button>
              <Button variant="quiet" className={confirmUninstall ? "danger" : ""} onClick={onUninstall}>
                {confirmUninstall ? "确定卸载" : "卸载"}
              </Button>
              {checkNote ? <span className="d">{checkNote}</span> : null}
            </div>
          ) : null}
        </aside>
      </div>
    </div>
  );
}

/** Market grid (`.mkt`). */
export function MarketGrid({
  sources,
  sourceOpen,
  onToggleSources,
  onAddSource,
  addSourceOpen,
  onSubmitSource,
  onCancelAddSource,
  kinds,
  kind,
  onKind,
  query,
  market,
  installed,
  onOpen,
  onOpenInstalled,
  onInstall,
}: {
  sources: string[];
  sourceOpen: boolean;
  onToggleSources: () => void;
  onAddSource: () => void;
  addSourceOpen?: boolean;
  onSubmitSource?: (repo: string) => void;
  onCancelAddSource?: () => void;
  kinds: string[];
  kind: string;
  onKind: (k: string) => void;
  query: string;
  market: PluginModel[];
  installed: PluginModel[];
  onOpen: (id: string) => void;
  /** An installed plugin's row: its page among the installed ones. */
  onOpenInstalled: (id: string) => void;
  onInstall: (id: string) => void;
}) {
  const [repo, setRepo] = useState("");
  const q = query.trim().toLowerCase();
  const pass = (p: PluginModel) => (!kind || p.kind === kind) && (!q || (p.name + p.kind + (p.desc ?? "")).toLowerCase().includes(q));
  const todo = market.filter(pass);
  const have = installed.filter(pass);
  return (
    <div className="mkt">
      <div className="sh">
        <h1>市场</h1>
        <span className="sp" />
        <Button className={sourceOpen ? "on" : ""} onClick={onToggleSources}>
          市场来源
        </Button>
      </div>
      {sourceOpen ? (
        <div className="msrc">
          {sources.map((s) => (
            <div key={s} className="srow">
              <Icon name="gh" />
              <span className="mono">{s}</span>
            </div>
          ))}
          {addSourceOpen ? (
            <form
              className="srow"
              onSubmit={(e) => {
                e.preventDefault();
                if (repo.trim()) onSubmitSource?.(repo.trim());
                setRepo("");
              }}
            >
              <input
                className="pinput"
                aria-label="市场仓库"
                placeholder="owner/repo 或 git URL"
                value={repo}
                onChange={(e) => setRepo(e.target.value)}
                autoFocus
              />
              <Button type="submit" size="sm">
                加上
              </Button>
              <Button type="button" variant="quiet" size="sm" onClick={onCancelAddSource}>
                取消
              </Button>
            </form>
          ) : (
            <div className="srow">
              <Button variant="quiet" icon="plus" onClick={onAddSource}>
                添加
              </Button>
            </div>
          )}
        </div>
      ) : null}
      <div className="chips">
        {["", ...kinds].map((k) => (
          <button key={k} type="button" className={`chip${kind === k ? " on" : ""}`} onClick={() => onKind(k)}>
            {k || "全部"}
          </button>
        ))}
      </div>
      {todo.length ? (
        <div className="mgrid">
          {todo.map((p) => (
            <MarketCard key={p.id} p={p} onOpen={() => onOpen(p.id)} onInstall={() => onInstall(p.id)} />
          ))}
        </div>
      ) : (
        <div className="pnone">{q || kind ? "没有未安装的插件" : "市场中的插件均已安装"}</div>
      )}
      {have.length ? (
        <>
          <div className="mh">已安装 {have.length} 个</div>
          <div className="mitems">
            {have.map((p) => (
              <InstalledItem key={p.id} p={p} onOpen={() => onOpenInstalled(p.id)} />
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}

function MarketCard({ p, onOpen, onInstall }: { p: PluginModel; onOpen: () => void; onInstall?: () => void }) {
  return (
    <div className="mcard" role="button" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="mt">
        {p.engine ? <Aic actor={p.engine} /> : <span className="aic"><Icon name={(p.icon as IconName) || "dot"} /></span>}
        <div>
          <b>{p.name}</b>
          <span className="mk">{p.kind}</span>
        </div>
      </div>
      <p>{p.desc || p.sub || ""}</p>
      <div className="mf">
        <Button
          size="sm"
          variant="pri"
          onClick={(e) => {
            e.stopPropagation();
            onInstall?.();
          }}
        >
          安装
        </Button>
      </div>
    </div>
  );
}

function InstalledItem({ p, onOpen }: { p: PluginModel; onOpen: () => void }) {
  return (
    <button type="button" className="mitem" onClick={onOpen}>
      {p.engine ? <Aic actor={p.engine} size="sm" /> : <span className="aic"><Icon name={(p.icon as IconName) || "dot"} /></span>}
      <span className="nm">{p.name}</span>
      <span className="kd">{p.kind}</span>
      <span className="mstate">
        {p.error ? (
          <span className="bad">出错</span>
        ) : p.update ? (
          <span className="hasupd">有更新</span>
        ) : !p.enabled ? (
          "已关闭"
        ) : p.needsConfiguration ? (
          "未配置"
        ) : (
          "已启用"
        )}
      </span>
    </button>
  );
}

/** Market detail page (`.pg`). */
export function MarketDetail({
  m,
  installed,
  onBack,
  onInstall,
}: {
  m: PluginModel;
  installed?: boolean;
  onBack: () => void;
  onInstall: () => void;
}) {
  const gives = m.sections?.[0]?.rows ?? [];
  const needs = m.sections?.[1]?.rows ?? [];
  return (
    <div className="pg">
      <button type="button" className="gbtn back2" onClick={onBack}>
        <Icon name="back" />
        市场
      </button>
      <div className="pgh">
        <span className="aic"><Icon name={(m.icon as IconName) || "dot"} /></span>
        <div className="pghi">
          <h1>{m.name}</h1>
          <p className="pgdesc">{m.desc}</p>
          <p className="d">{m.kind}</p>
        </div>
        <div className="pgstate">
          {installed ? (
            <span className="d">已安装</span>
          ) : (
            <Button variant="pri" onClick={onInstall}>
              安装
            </Button>
          )}
        </div>
      </div>
      {gives.length ? (
        <Group title="提供的能力">
          {gives.map((r, i) => (
            <SettingsRow key={i} kv label={r.label} value={r.value} />
          ))}
        </Group>
      ) : null}
      {needs.length ? (
        <Group title="安装后需配置">
          {needs.map((r, i) => (
            <SettingsRow key={i} kv label={r.label} />
          ))}
        </Group>
      ) : null}
      <Group title="版本">
        <SettingsRow kv label="版本" value={<span className="mono">{m.version}</span>} />
        <SettingsRow kv label="来源" value={<span className="mono">{m.source}</span>} status={m.commit ? { text: `提交 ${m.commit}` } : undefined} />
      </Group>
    </div>
  );
}
