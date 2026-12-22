import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { tabDrag, type TabDrag } from "../app/tabDrag";
import { useBreakpoints } from "../hooks/useWidth";
import { Tabs, type TabInfo } from "./Tabs";
import { IconButton } from "./controls";
import { Icon } from "../icons";
import { StateGlyph } from "./StateGlyph";

export interface PaneState {
  open: boolean;
  /** Explicit context (file/diff/agent click) — survives resize-to-mobile. */
  ctx: PaneContext | null;
  tab: string;
  sticky: boolean;
  /** User closed a worker pane; don't auto-open it again for workers. */
  noAuto: boolean;
}

export type PaneContext =
  | { kind: "wt"; sessionId: string }
  | { kind: "agent"; agentId: string }
  | { kind: "ws"; projectId: string; branch: string; sessionId?: string };

export const initialPane: PaneState = {
  open: false,
  ctx: null,
  tab: "diff",
  sticky: false,
  noAuto: false,
};

/**
 * The three-region app frame (`.app` grid): sidebar | work (tabs + panes) |
 * right pane. Owns the width-threshold presentation; pane open/close policy
 * lives in `shouldAutoOpenPane`.
 */
export function AppFrame({
  theme,
  busy,
  sideOpen,
  pane,
  splitId,
  tabs,
  activeKey,
  sidebar,
  onGoTab,
  onCloseTab,
  onPinTab,
  onNew,
  onTogglePane,
  onOpenSide,
  onPalette,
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
  theme: "light" | "dark";
  busy?: boolean;
  sideOpen: boolean;
  pane: PaneState;
  splitId: string | null;
  tabs: TabInfo[];
  activeKey: string;
  sidebar: ReactNode;
  /** Gallery override for the mobile breakpoint (the toggle). */
  forceMobile?: boolean;
  onGoTab: (key: string) => void;
  onCloseTab: (key: string) => void;
  onPinTab?: (key: string) => void;
  onNew: () => void;
  onTogglePane: () => void;
  onOpenSide: () => void;
  onPalette: () => void;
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
  const sideWasOpen = useRef(isMobile && sideOpen);
  const { sw, rw, startResize, resetWidths } = usePaneWidths();

  useEffect(() => {
    const side = document.getElementById("side");
    const hidden = isMobile && !sideOpen;
    if (side) {
      side.toggleAttribute("inert", hidden);
      if (hidden) side.setAttribute("aria-hidden", "true");
      else side.removeAttribute("aria-hidden");
    }

    const tabs = document.getElementById("tabs");
    const menuButton =
      tabs?.querySelector<HTMLButtonElement>(
        'button[aria-controls="side"], button[aria-label="菜单"], button[aria-label="打开侧边栏"], button[aria-label="关闭侧边栏"]',
      ) ?? tabs?.querySelector<HTMLButtonElement>("button");
    if (menuButton && isMobile) {
      menuButton.setAttribute("aria-controls", "side");
      menuButton.setAttribute("aria-expanded", String(sideOpen));
    } else if (menuButton) {
      menuButton.removeAttribute("aria-controls");
      menuButton.removeAttribute("aria-expanded");
    }

    const wasOpen = sideWasOpen.current;
    if (isMobile && sideOpen && !wasOpen) {
      side?.querySelector<HTMLElement>(".find")?.focus();
    } else if (isMobile && !sideOpen && wasOpen) {
      menuButton?.focus();
    }
    sideWasOpen.current = isMobile && sideOpen;
  }, [isMobile, sideOpen, sidebar]);

  useEffect(() => {
    const paneOnTop = isMobile && pane.open && !!rightPane;
    if (!isMobile || (!sideOpen && !paneOnTop)) return;
    const onKeyDown = (e: KeyboardEvent) => {
      // Menus, the search palette, and modal dialogs own the topmost Escape.
      if (e.key !== "Escape" || document.querySelector(".menu, #ov.open, dialog[open]")) return;
      e.preventDefault();
      if (paneOnTop) onTogglePane();
      else onOpenSide();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isMobile, sideOpen, pane.open, rightPane, onOpenSide, onTogglePane]);
  const paneButton = rightPane ? (
    <IconButton icon="panel" active={pane.open} label="右边栏" onClick={onTogglePane} />
  ) : null;

  const appClass = [
    "app",
    pane.open && rightPane ? "rp-open" : "",
    sideOpen ? "side-open" : "",
    busy ? "busy" : "",
    dragging ? "tab-drag" : "",
    over ? `over-${over}` : "",
  ]
    .filter(Boolean)
    .join(" ");

  const style = !isMobile ? ({ "--sw": `${sw}px`, "--rw": `${rw}px` } as React.CSSProperties) : undefined;
  return (
    <div className={appClass} data-theme={theme} id="app" style={style}>
      {sidebar}
      {!isMobile ? (
        <div
          className="splitter side-split"
          role="separator"
          aria-orientation="vertical"
          aria-label="拖窄或拖宽侧边栏"
          onPointerDown={(e) => startResize("side", e)}
          onDoubleClick={resetWidths}
        />
      ) : null}
      <main className={`work${over === "centre" ? " drop" : ""}`} {...dropProps("centre")}>
        <Tabs
          tabs={tabs}
          activeKey={activeKey}
          mobile={isMobile}
          paneButton={paneButton}
          onGo={onGoTab}
          onClose={onCloseTab}
          onPinTab={onPinTab}
          onDragStart={onTabDragStart}
          onDragEnd={onTabDragEnd}
          onNew={onNew}
          onSide={onOpenSide}
          onPalette={onPalette}
          onHome={() => onGoTab("home")}
        />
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
      <aside className={`rp${over === "pane" ? " drop" : ""}`} id="rp" {...dropProps("pane")}>
        {!isMobile && pane.open && rightPane ? (
          <div
            className="splitter rp-split"
            role="separator"
            aria-orientation="vertical"
            aria-label="拖窄或拖宽右边栏"
            onPointerDown={(e) => startResize("pane", e)}
            onDoubleClick={resetWidths}
          />
        ) : null}
        {pane.open ? rightPane : null}
      </aside>
      {isMobile && sideOpen ? (
        <div
          className="side-scrim"
          aria-hidden
          onClick={onOpenSide}
          style={{ position: "fixed", inset: 0, zIndex: 39, background: "rgba(0,0,0,.35)" }}
        />
      ) : null}
    </div>
  );
}

const SIDE_KEY = "prakta-sw";
const PANE_KEY = "prakta-rw";
export const SIDE_WIDTH = { default: 272, min: 180, max: 460 };
export const PANE_WIDTH = { default: 460, min: 300, max: 820 };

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

// Width policy lives in panePolicy.ts (unit-tested there).
export {
  shouldAutoOpenPane,
  paneCoexistsWithSplit,
  splitAllowed,
} from "./panePolicy";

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

export type PaneTargetRef = { kind: "wt"; sessionId: string } | { kind: "agent"; agentId: string };

/** Right-pane tab strip (`.rtabs`). */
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
}: {
  tabs: Array<{ id: string; label: string; icon?: string; glyph?: ReactNode }>;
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
}) {
  return (
    <div className="rtabs">
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          className={`rtab${active === t.id ? " on" : ""}`}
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
          {t.glyph ?? <Icon name={(t.icon ?? "panel") as Parameters<typeof Icon>[0]["name"]} />}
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
      <IconButton icon="close" label="关闭" onClick={onClose} />
    </div>
  );
}

/** Local pane-tab state helper. */
export function usePaneTab(initial = "diff") {
  const [tab, setTab] = useState(initial);
  return { tab, setTab };
}
