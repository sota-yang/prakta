import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Icon } from "../icons";

export interface MenuItem {
  group?: string;
  /** A line between items; everything else is ignored. */
  divider?: boolean;
  icon?: ReactNode;
  label?: ReactNode;
  /** A second, quieter line. */
  detail?: ReactNode;
  mono?: boolean;
  right?: ReactNode;
  checked?: boolean;
  onPick?: () => void;
}

/**
 * Fixed-position popover menu replicating prototype `menu()` (L2070):
 * min 220 / max 320 wide, flips above when it overflows, clamped to [8, w-8].
 */
export function Menu({
  anchor,
  items,
  onClose,
}: {
  anchor: DOMRect | null;
  items: MenuItem[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number }>({ top: 0, left: 0 });

  useEffect(() => {
    returnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => {
      if (returnFocusRef.current?.isConnected) returnFocusRef.current.focus();
    };
  }, []);

  useEffect(() => {
    ref.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();
  }, [anchor]);

  useLayoutEffect(() => {
    if (!anchor || !ref.current) return;
    const el = ref.current;
    const h = el.offsetHeight;
    const w = el.offsetWidth;
    let top = anchor.bottom + 6;
    if (top + h > window.innerHeight - 8) top = Math.max(8, anchor.top - h - 6);
    // A button near the right edge opens its menu to the left, over its own surface.
    const wanted = anchor.left + anchor.width / 2 > window.innerWidth * 0.6 ? anchor.right - w : anchor.left;
    const left = Math.max(8, Math.min(wanted, window.innerWidth - w - 8));
    setPos({ top, left });
  }, [anchor, items]);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    // A route change (tab switch, Back, palette jump) leaves the menu's anchor behind.
    window.addEventListener("hashchange", onClose);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("hashchange", onClose);
    };
  }, [onClose]);

  if (!anchor || items.length === 0) return null;
  return createPortal(
    <div
      ref={ref}
      className="menu"
      style={{ top: pos.top, left: pos.left }}
      role="menu"
      onKeyDown={(e) => {
        if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
        const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]'));
        if (!items.length) return;
        const current = items.indexOf(document.activeElement as HTMLButtonElement);
        const next =
          e.key === "Home"
            ? 0
            : e.key === "End"
              ? items.length - 1
              : e.key === "ArrowDown"
                ? (current + 1) % items.length
                : (current - 1 + items.length) % items.length;
        e.preventDefault();
        items[next]?.focus();
      }}
    >
      {items.map((it, i) =>
        it.divider ? (
          <hr key={`d${i}`} />
        ) : it.group ? (
          <div key={`g${i}`} className="g">
            {it.group}
          </div>
        ) : (
          <button
            key={i}
            type="button"
            className="mi"
            role="menuitem"
            onClick={() => {
              it.onPick?.();
              onClose();
            }}
          >
            {it.icon}
            <span className="x">
              <span className={it.mono ? "mono" : undefined}>{it.label}</span>
              {it.detail ? <small>{it.detail}</small> : null}
            </span>
            {it.right ? <span className="r">{it.right}</span> : null}
            {it.checked ? <span className="ck"><Icon name="tick" /></span> : null}
          </button>
        ),
      )}
    </div>,
    document.body,
  );
}

/**
 * Imperative-friendly menu anchor hook. Call `open(e.currentTarget, items)`
 * from a click handler; render `<Menu .../>` once.
 */
export function useMenu() {
  const [state, setState] = useState<{ anchor: DOMRect; items: MenuItem[] } | null>(null);
  const close = useCallback(() => setState(null), []);
  const open = useCallback((el: HTMLElement, items: MenuItem[]) => {
    if (items.length === 0) {
      setState(null);
      return;
    }
    setState({ anchor: el.getBoundingClientRect(), items });
  }, []);
  const menu = state ? (
    <Menu anchor={state.anchor} items={state.items} onClose={close} />
  ) : null;
  return { open, close, menu };
}
