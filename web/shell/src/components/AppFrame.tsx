import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { tabDrag, type TabDrag } from "../app/tabDrag";
import { useBreakpoints } from "../hooks/useWidth";
import { Tabs, TopBar, type TabInfo } from "./Tabs";
import { IconButton } from "./controls";
import { Icon } from "../icons";
import { StateGlyph } from "./StateGlyph";

export type PaneContext =
  | { kind: "wt"; sessionId: string }
  /** `sessionId`: the conversation with it that is on screen. */
  | { kind: "agent"; agentId: string; sessionId?: string }
  | { kind: "ws"; projectId: string; branch: string; sessionId?: string };

/** The side panel of one conversation. It opens only when the owner opens it. */
export interface PaneState {
  open: boolean;
  tab: string;
  /** What it shows when that is not the conversation on screen. */
  ctx: PaneContext | null;
  /** The file 改动 was opened at; a new object each time, so asking for the same file again shows it again. */
  file?: { path: string };
}

export const closedPane: PaneState = { open: false, tab: "changes", ctx: null };

/**
 * The three regions of the window: sidebar, work, side panel. In simple mode
 * the work region holds one view; pro mode puts the open views in tabs.
 */
export function AppFrame({
  mode,
  busy,
  sideOpen,
  sideClosed,
  pane,
  paneFull,
  splitId,
  tabs,
  activeKey,
  sidebar,
  viewTitle,
  notice,
  onGoTab,
  onCloseTab,
  onPinTab,
  onNew,
  onBack,
  onTogglePane,
  onOpenSide,
  onCloseSide,
  mainPane,
  splitPane,
  rightPane,
  forceMobile,
  dragging,
  onTabDragStart,
  onTabDragEnd,
  onDropCentre,
  onDropPane,
}: {
  mode: "simple" | "pro";
  busy?: boolean;
  /** The drawer of a narrow window. */
  sideOpen: boolean;
  /** Folded away by the owner on a wide window. */
  sideClosed?: boolean;
  pane: PaneState;
  paneFull?: boolean;
  splitId: string | null;
  tabs: TabInfo[];
  activeKey: string;
  sidebar: ReactNode;
  /** Set for a view without a header of its own: simple mode draws one with a way back. */
  viewTitle?: string;
  /** A line above the view, such as unsaved work elsewhere. */
  notice?: ReactNode;
  /** Gallery override for the narrow breakpoint (the toggle). */
  forceMobile?: boolean;
  onGoTab: (key: string) => void;
  onCloseTab: (key: string) => void;
  onPinTab?: (key: string) => void;
  onNew: () => void;
  onBack: () => void;
  onTogglePane: () => void;
  onOpenSide: () => void;
  onCloseSide?: (closed: boolean) => void;
  mainPane: ReactNode;
  splitPane?: ReactNode;
  rightPane?: ReactNode;
  /** The tab being dragged, for the drop targets' highlight. */
  dragging?: TabDrag | null;
  onTabDragStart?: (payload: TabDrag) => void;
  onTabDragEnd?: () => void;
  onDropCentre?: (payload: TabDrag) => void;
  onDropPane?: (payload: TabDrag) => void;
}) {
  const bp = useBreakpoints();
  const [over, setOver] = useState<"centre" | "pane" | null>(null);
  const accepts = (where: "centre" | "pane") =>
    !!dragging && (where === "centre" ? dragging.from === "pane" : dragging.from === "centre");
  const dropProps = (where: "centre" | "pane") => ({
    onDragOver: (e: React.DragEvent) => {
      if (!accepts(where)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
      setOver(where);
    },
    onDragLeave: () => setOver((o) => (o === where ? null : o)),
    onDrop: (e: React.DragEvent) => {
      if (!accepts(where)) return;
      e.preventDefault();
      setOver(null);
      const payload = tabDrag.get(e);
      if (payload) (where === "centre" ? onDropCentre : onDropPane)?.(payload);
      tabDrag.end();
    },
  });
  const isMobile = forceMobile ?? bp.isMobile;
  const folded = !isMobile && !!sideClosed;
  const paneOpen = pane.open && !!rightPane;
  const sideWasOpen = useRef(isMobile && sideOpen);
  const { sw, rw, startResize, resetWidths } = usePaneWidths();

  useEffect(() => {
    const side = document.getElementById("side");
    const hidden = isMobile ? !sideOpen : folded;
    if (side) {
      side.toggleAttribute("inert", hidden);
      if (hidden) side.setAttribute("aria-hidden", "true");
      else side.removeAttribute("aria-hidden");
    }
    const menuButton = document.querySelector<HTMLButtonElement>('#tabs button[aria-label="菜单"]');
    menuButton?.setAttribute("aria-controls", "side");
    menuButton?.setAttribute("aria-expanded", String(sideOpen));
    const wasOpen = sideWasOpen.current;
    if (isMobile && sideOpen && !wasOpen) side?.querySelector<HTMLElement>(".navitem")?.focus();
    else if (isMobile && !sideOpen && wasOpen) menuButton?.focus();
    sideWasOpen.current = isMobile && sideOpen;
  }, [isMobile, sideOpen, folded, sidebar]);

  useEffect(() => {
    const paneOnTop = isMobile && paneOpen;
    if (!isMobile || (!sideOpen && !paneOnTop)) return;
    const onKeyDown = (e: KeyboardEvent) => {
      // Menus, the search palette, and modal dialogs own the topmost Escape.
      if (e.key !== "Escape" || document.querySelector(".menu, .popover, #ov.open, dialog[open]")) return;
      e.preventDefault();
      if (paneOnTop) onTogglePane();
      else onOpenSide();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isMobile, sideOpen, paneOpen, onOpenSide, onTogglePane]);
  const paneButton = rightPane ? <PaneButton open={pane.open} onToggle={onTogglePane} /> : null;

  const appClass = [
    "app",
    mode,
    paneOpen ? "rp-open" : "",
    paneOpen && paneFull ? "rp-full" : "",
    sideOpen ? "side-open" : "",
    folded ? "side-closed" : "",
    busy ? "busy" : "",
    dragging ? "tab-drag" : "",
    over ? `over-${over}` : "",
  ]
    .filter(Boolean)
    .join(" ");

  const style = !isMobile ? ({ "--sw": `${sw}px`, "--rw": `${rw}px` } as React.CSSProperties) : undefined;
  return (
    <div className={appClass} id="app" style={style}>
      {sidebar}
      {!isMobile && !folded ? (
        <div
          className="splitter side-split"
          role="separator"
          aria-orientation="vertical"
          aria-label="拖动调整侧栏宽度"
          onPointerDown={(e) => startResize("side", e)}
          onDoubleClick={resetWidths}
        />
      ) : null}
      <main className={`work${over === "centre" ? " drop" : ""}`} {...dropProps("centre")}>
        {folded && onCloseSide ? (
          <IconButton icon="side" className="openside" label="展开侧栏" onClick={() => onCloseSide(false)} />
        ) : null}
        {isMobile ? (
          <TopBar
            tabs={tabs}
            activeKey={activeKey}
            paneButton={paneButton}
            onGo={onGoTab}
            onSide={onOpenSide}
            onBack={viewTitle ? onBack : undefined}
          />
        ) : mode === "pro" ? (
          <Tabs
            tabs={tabs}
            activeKey={activeKey}
            paneButton={paneButton}
            onGo={onGoTab}
            onClose={onCloseTab}
            onPinTab={onPinTab}
            onDragStart={onTabDragStart}
            onDragEnd={onTabDragEnd}
            onNew={onNew}
          />
        ) : viewTitle ? (
          <div className="viewbar">
            <button type="button" className="backlink" onClick={onBack}>
              <Icon name="back" />
              返回
            </button>
            <span className="el">{viewTitle}</span>
            <span className="sp" />
            {paneButton}
          </div>
        ) : null}
        {notice}
        <div className="panes">
          <section className="pane" data-pane="main">
            {mainPane}
          </section>
          {splitId ? (
            <section className="pane" data-pane="split">
              {splitPane}
            </section>
          ) : null}
        </div>
      </main>
      <aside className={`rp${over === "pane" ? " drop" : ""}`} id="rp" aria-label="右侧面板" {...dropProps("pane")}>
        {!isMobile && paneOpen && !paneFull ? (
          <div
            className="splitter rp-split"
            role="separator"
            aria-orientation="vertical"
            aria-label="拖动调整面板宽度"
            onPointerDown={(e) => startResize("pane", e)}
            onDoubleClick={resetWidths}
          />
        ) : null}
        {pane.open ? rightPane : null}
      </aside>
      {isMobile && sideOpen ? <div className="side-scrim" aria-hidden onClick={onOpenSide} /> : null}
    </div>
  );
}

/** Opens and closes the side panel; shown only where the panel has something to show. */
export function PaneButton({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return <IconButton icon="panel" active={open} aria-pressed={open} label="右侧面板" onClick={onToggle} />;
}

const SIDE_KEY = "prakta-sw";
const PANE_KEY = "prakta-rw";
export const SIDE_WIDTH = { default: 268, min: 200, max: 460 };
export const PANE_WIDTH = { default: 520, min: 320, max: 1000 };

function storedWidth(key: string, bounds: { default: number; min: number; max: number }): number {
  try {
    const raw = typeof localStorage !== "undefined" ? localStorage.getItem(key) : null;
    const n = raw ? Number(raw) : NaN;
    if (Number.isFinite(n) && n >= bounds.min && n <= bounds.max) return n;
  } catch {
    // storage unavailable: use the default
  }
  return bounds.default;
}

/** Sidebar and right-pane widths, dragged from the splitters and kept in localStorage. */
export function usePaneWidths() {
  const [sw, setSw] = useState(() => storedWidth(SIDE_KEY, SIDE_WIDTH));
  const [rw, setRw] = useState(() => storedWidth(PANE_KEY, PANE_WIDTH));
  const drag = useRef<{ which: "side" | "pane"; startX: number; startW: number } | null>(null);

  const startResize = useCallback(
    (which: "side" | "pane", e: React.PointerEvent) => {
      e.preventDefault();
      drag.current = { which, startX: e.clientX, startW: which === "side" ? sw : rw };
      const onMove = (ev: PointerEvent) => {
        const d = drag.current;
        if (!d) return;
        const dx = ev.clientX - d.startX;
        if (d.which === "side") {
          setSw(Math.min(SIDE_WIDTH.max, Math.max(SIDE_WIDTH.min, d.startW + dx)));
        } else {
          // Dragging the right pane's left edge: moving left widens it.
          setRw(Math.min(PANE_WIDTH.max, Math.max(PANE_WIDTH.min, d.startW - dx)));
        }
      };
      const onUp = () => {
        drag.current = null;
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    },
    [sw, rw],
  );

  useEffect(() => {
    try {
      localStorage.setItem(SIDE_KEY, String(sw));
    } catch {
      // ignore
    }
  }, [sw]);
  useEffect(() => {
    try {
      localStorage.setItem(PANE_KEY, String(rw));
    } catch {
      // ignore
    }
  }, [rw]);

  const resetWidths = useCallback(() => {
    setSw(SIDE_WIDTH.default);
    setRw(PANE_WIDTH.default);
  }, []);

  return { sw, rw, startResize, resetWidths };
}

/** Split header (`.ph`). */
export function SplitHeader({
  title,
  mono,
  state,
  onPromote,
  onClose,
}: {
  title: string;
  mono?: boolean;
  state?: TabInfo["state"];
  onPromote?: () => void;
  onClose?: () => void;
}) {
  return (
    <div className="ph">
      {state ? <StateGlyph state={state} /> : null}
      <span className={`tt${mono ? " mono" : ""}`}>{title}</span>
      <span className="sp" />
      <button type="button" className="gbtn" onClick={onPromote}>
        <Icon name="upright" />
        单独打开
      </button>
      <IconButton icon="close" label="关闭" onClick={onClose} />
    </div>
  );
}

export interface PaneTab {
  id: string;
  label: string;
  /** State of a view parked in the panel. */
  glyph?: ReactNode;
}

export type PaneTargetRef = { kind: "wt"; sessionId: string } | { kind: "agent"; agentId: string };

/** The side panel's tabs, with 放大 and close at the end. */
export function PaneTabs({
  tabs,
  active,
  onSelect,
  onClose,
  onCloseTab,
  draggable,
  drag,
  onTabDragStart,
  onTabDragEnd,
  marker,
  full,
  onFull,
}: {
  tabs: PaneTab[];
  active: string;
  onSelect: (id: string) => void;
  onClose: () => void;
  /** Per-tab close (parked tabs); when absent, only the pane's own close shows. */
  onCloseTab?: (id: string) => void;
  /** Tabs can be dragged to the centre when the shell offers `drag`. */
  draggable?: boolean;
  drag?: { target: PaneTargetRef };
  onTabDragStart?: (payload: TabDrag) => void;
  onTabDragEnd?: () => void;
  /** Small context marker at the right edge (e.g. the machine name). */
  marker?: ReactNode;
  full?: boolean;
  onFull?: (full: boolean) => void;
}) {
  return (
    <div className="rtabs" role="tablist" aria-label="面板内容">
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={active === t.id}
          className="rtab"
          draggable={draggable}
          onDragStart={(e) => {
            if (!draggable || !drag) return;
            const payload: TabDrag = { from: "pane", target: drag.target, tab: t.id };
            tabDrag.start(payload, e);
            onTabDragStart?.(payload);
          }}
          onDragEnd={() => {
            tabDrag.end();
            onTabDragEnd?.();
          }}
          onClick={() => onSelect(t.id)}
        >
          {t.glyph}
          {t.label}
          {t.id.startsWith("extra:") && onCloseTab ? (
            <span
              className="x"
              role="button"
              tabIndex={-1}
              aria-label={`关闭 ${t.label}`}
              onClick={(e) => {
                e.stopPropagation();
                onCloseTab(t.id);
              }}
            >
              <Icon name="close" />
            </span>
          ) : null}
        </button>
      ))}
      <span className="sp" />
      {marker}
      {onFull ? (
        <IconButton icon="full" className="no-m" label={full ? "还原" : "放大"} aria-pressed={!!full} onClick={() => onFull(!full)} />
      ) : null}
      <IconButton icon="close" label="关闭面板" onClick={onClose} />
    </div>
  );
}
