import { Icon } from "../icons";
import { tabDrag, type TabDrag } from "../app/tabDrag";
import { StateGlyph } from "./StateGlyph";
import { IconButton } from "./controls";

export interface TabInfo {
  key: string;
  title: string;
  glyph?: React.ReactNode;
  icon?: Parameters<typeof Icon>[0]["name"];
  state?: "idle" | "run" | "wait" | "done" | "err";
  mono?: boolean;
  count?: number;
  pinned?: boolean;
  /** VSCode preview tab: italic label, replaced by the next single-click open. */
  preview?: boolean;
  /** Unsaved changes: a dot beside the title. */
  dirty?: boolean;
}

/** Desktop tab strip (`.tabs`) and mobile top bar (`.tabs` with `.mt`). */
export function Tabs({
  tabs,
  activeKey,
  mobile,
  paneButton,
  onGo,
  onClose,
  onNew,
  onSide,
  onPalette,
  onHome,
  onDragStart,
  onDragEnd,
  onPinTab,
}: {
  tabs: TabInfo[];
  activeKey: string;
  mobile: boolean;
  paneButton?: React.ReactNode;
  onGo: (key: string) => void;
  onClose: (key: string) => void;
  onNew: () => void;
  onSide: () => void;
  onPalette: () => void;
  onHome: () => void;
  onDragStart?: (payload: TabDrag) => void;
  onDragEnd?: () => void;
  onPinTab?: (key: string) => void;
}) {
  const active = tabs.find((t) => t.key === activeKey) ?? tabs[0];
  if (mobile && active) {
    return (
      <div className="tabs" id="tabs">
        <IconButton icon="menu" label="菜单" onClick={onSide} />
        <div className="mt">
          {active.glyph ??
            (active.state ? <StateGlyph state={active.state} /> : <Icon name={active.icon ?? "doc"} />)}
          <select
            className="mt-title"
            aria-label="已打开的工作"
            value={active.key}
            onChange={(event) => onGo(event.target.value)}
          >
            {tabs.map((tab) => (
              <option key={tab.key} value={tab.key}>
                {tab.title}
                {tab.count ? ` (${tab.count})` : ""}
                {tab.dirty ? " •" : ""}
              </option>
            ))}
          </select>
          {active.count ? <span className="cnt" style={{ color: "var(--wait)" }}>{active.count}</span> : null}
        </div>
        <span className="sp" />
        {activeKey !== "home" ? <IconButton icon="inbox" label="总览" onClick={onHome} /> : null}
        <IconButton icon="search" label="搜索" onClick={onPalette} />
        {paneButton}
      </div>
    );
  }
  return (
    <div className="tabs" id="tabs">
      {tabs.map((t) => (
        <div
          key={t.key}
          className={`tab${t.key === activeKey ? " on" : ""}${t.pinned ? " pin" : ""}${t.preview ? " preview" : ""}`}
          role="tab"
          aria-selected={t.key === activeKey}
          tabIndex={0}
          title={t.title}
          draggable
          onDragStart={(e) => {
            const payload: TabDrag = { from: "centre", key: t.key };
            tabDrag.start(payload, e);
            onDragStart?.(payload);
          }}
          onDragEnd={() => {
            tabDrag.end();
            onDragEnd?.();
          }}
          onClick={() => onGo(t.key)}
          onDoubleClick={() => onPinTab?.(t.key)}
          onKeyDown={(e) => {
            if (e.key === "Enter") onGo(t.key);
          }}
          onAuxClick={(e) => {
            if (e.button === 1 && !t.pinned) onClose(t.key);
          }}
        >
          {t.glyph ??
            (t.state ? <StateGlyph state={t.state} /> : <Icon name={t.icon ?? "doc"} />)}
          <span className={`tt${t.mono ? " mono" : ""}`}>{t.title}</span>
          {t.count ? <span className="cnt">{t.count}</span> : null}
          {t.dirty ? <span className="tdot" aria-label="有未保存的更改" /> : null}
          {!t.pinned ? (
            <span
              className="x"
              role="button"
              tabIndex={-1}
              aria-label={`关闭 ${t.title}`}
              onClick={(e) => {
                e.stopPropagation();
                onClose(t.key);
              }}
            >
              <Icon name="close" />
            </span>
          ) : null}
        </div>
      ))}
      <IconButton icon="plus" title="新建对话" label="新建对话" onClick={onNew} />
      <span className="sp" />
      {paneButton}
    </div>
  );
}
