import { useEffect, useLayoutEffect, useRef, useState } from "react";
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

function tabGlyph(t: TabInfo) {
  return t.glyph ?? (t.state ? <StateGlyph state={t.state} /> : <Icon name={t.icon ?? "doc"} />);
}

/** The open views as tabs (pro mode on a wide window). */
export function Tabs({
  tabs,
  activeKey,
  paneButton,
  onGo,
  onClose,
  onNew,
  onDragStart,
  onDragEnd,
  onPinTab,
}: {
  tabs: TabInfo[];
  activeKey: string;
  paneButton?: React.ReactNode;
  onGo: (key: string) => void;
  onClose: (key: string) => void;
  onNew: () => void;
  onDragStart?: (payload: TabDrag) => void;
  onDragEnd?: () => void;
  onPinTab?: (key: string) => void;
}) {
  const stripRef = useRef<HTMLDivElement | null>(null);
  const [overflow, setOverflow] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const [query, setQuery] = useState("");
  const listRef = useRef<HTMLDivElement | null>(null);

  // The strip scrolls inside itself; the end controls stay pinned. Re-measure
  // when the tab set changes or the window resizes.
  useLayoutEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const measure = () => setOverflow(strip.scrollWidth > strip.clientWidth + 1);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(strip);
    return () => ro.disconnect();
  }, [tabs]);

  // Keep the active tab visible without scrolling the page vertically. Only
  // react to the active tab or the set of tabs — not to re-renders of the same
  // tabs, which would fight the owner's own horizontal scroll.
  const keySig = tabs.map((t) => t.key).join("\n");
  useEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const el = Array.from(strip.querySelectorAll<HTMLElement>(".tab")).find(
      (n) => n.dataset.key === activeKey,
    );
    if (!el) return;
    const sr = strip.getBoundingClientRect();
    const er = el.getBoundingClientRect();
    if (er.left < sr.left) strip.scrollLeft -= sr.left - er.left + 8;
    else if (er.right > sr.right) strip.scrollLeft += er.right - sr.right + 8;
  }, [activeKey, keySig]);

  // The overflow list closes on Escape, an outside click, or once the strip
  // no longer overflows.
  useEffect(() => {
    if (!listOpen) return;
    const onDown = (e: MouseEvent) => {
      if (listRef.current && !listRef.current.contains(e.target as Node)) setListOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setListOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [listOpen]);
  const q = query.trim().toLowerCase();
  const listed = tabs.filter((t) => !q || t.title.toLowerCase().includes(q));
  // The list only makes sense while the strip overflows.
  const listShown = listOpen && overflow;
  return (
    <div className="tabs" id="tabs">
      <div className="tabstrip" role="tablist" ref={stripRef}>
        {tabs.map((t) => (
          <div
            key={t.key}
            data-key={t.key}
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
            {tabGlyph(t)}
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
      </div>
      <div className="tabend">
        <IconButton icon="plus" label="新对话" onClick={onNew} />
        {overflow ? (
          <div className="taball" ref={listRef}>
            <IconButton
              icon="down"
              label="全部标签"
              active={listShown}
              aria-haspopup="dialog"
              aria-expanded={listShown}
              onClick={() => {
                setListOpen((v) => !v);
                setQuery("");
              }}
            />
            {listShown ? (
              <div className="tablist-pop" role="dialog" aria-label="全部标签">
                <input
                  className="tablist-q"
                  aria-label="搜索标签"
                  placeholder="搜索标签"
                  autoFocus
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <div className="tablist-rows">
                  {listed.map((t) => (
                    <div
                      key={t.key}
                      className={`tabrow${t.key === activeKey ? " on" : ""}`}
                    >
                      <button
                        type="button"
                        className="tabrow-go"
                        onClick={() => {
                          onGo(t.key);
                          setListOpen(false);
                        }}
                      >
                        {tabGlyph(t)}
                        <span className={`tt${t.mono ? " mono" : ""}`}>{t.title}</span>
                        {t.count ? <span className="cnt">{t.count}</span> : null}
                        {t.dirty ? <span className="tdot" aria-label="有未保存的更改" /> : null}
                      </button>
                      {!t.pinned ? (
                        <button
                          type="button"
                          className="tabrow-x"
                          aria-label={`关闭 ${t.title}`}
                          onClick={() => onClose(t.key)}
                        >
                          <Icon name="close" />
                        </button>
                      ) : null}
                    </div>
                  ))}
                  {!listed.length ? <div className="tablist-none">没有匹配的标签</div> : null}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
        <span className="sp" />
        {paneButton}
      </div>
    </div>
  );
}

/** The one bar of a narrow window: the drawer, where you are, and the side panel. */
export function TopBar({
  tabs,
  activeKey,
  paneButton,
  onGo,
  onSide,
  onBack,
}: {
  /** More than one (pro mode) turns the title into a switcher. */
  tabs: TabInfo[];
  activeKey: string;
  paneButton?: React.ReactNode;
  onGo: (key: string) => void;
  onSide: () => void;
  onBack?: () => void;
}) {
  const active = tabs.find((t) => t.key === activeKey) ?? tabs[0];
  if (!active) return null;
  return (
    <div className="topbar" id="tabs">
      <IconButton icon="menu" label="菜单" onClick={onSide} />
      {onBack ? <IconButton icon="back" label="返回" onClick={onBack} /> : null}
      {tabs.length > 1 ? (
        <select
          className="topbar-title"
          aria-label="已打开的页面"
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
      ) : (
        <span className="topbar-title el">{active.title}</span>
      )}
      <span className="sp" />
      {activeKey !== "home" ? <IconButton icon="edit" label="新对话" onClick={() => onGo("home")} /> : null}
      {paneButton}
    </div>
  );
}
