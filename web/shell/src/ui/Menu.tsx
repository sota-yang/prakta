import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../icons";
import { cx } from "./controls";

interface MenuAction {
  label: string;
  detail?: string;
  icon?: ReactNode;
  /** The one chosen now. */
  on?: boolean;
  bad?: boolean;
  /** It opens a menu of its own. */
  more?: boolean;
  /** Only found by typing: too many to list. */
  hidden?: boolean;
  run: () => void;
}
export type MenuEntry = MenuAction | "-" | { heading: string } | null | false | undefined;

export interface MenuOptions {
  heading?: string;
  /** Placeholder of a search box over the entries. */
  find?: string;
  /** Stays above the entries. */
  top?: ReactNode;
}

/** An element the menu hangs from, or the point that was clicked. */
export type MenuAnchor = HTMLElement | { x: number; y: number };

export interface MenuSpec extends MenuOptions {
  at: MenuAnchor;
  entries: MenuEntry[];
}

const isAction = (e: MenuEntry): e is MenuAction => !!e && e !== "-" && "run" in e;

function boxOf(at: MenuAnchor) {
  if ("x" in at) return { left: at.x, top: at.y, bottom: at.y - 4 };
  const r = at.getBoundingClientRect();
  return { left: r.left, top: r.top, bottom: r.bottom };
}

/** The one open menu: it opens where the pointer is, never off the screen. */
export function Menu({ at, entries, heading, find, top, onClose }: MenuSpec & { onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [q, setQ] = useState("");
  const [place, setPlace] = useState<{ left: number; top?: number; bottom?: number }>({ left: 0, top: 0 });

  // Declared before the effect that moves the focus into the menu.
  useLayoutEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const menu = ref.current;
    return () => {
      const now = document.activeElement;
      if (before?.isConnected && (!now || now === document.body || menu?.contains(now))) before.focus({ preventScroll: true });
    };
  }, []);

  useLayoutEffect(() => {
    const menu = ref.current;
    if (!menu) return;
    const put = () => {
      const box = boxOf(at);
      const left = Math.max(8, Math.min(box.left, window.innerWidth - menu.offsetWidth - 8));
      const over = box.bottom + 4 + menu.offsetHeight > window.innerHeight - 8;
      setPlace(
        over && box.top - menu.offsetHeight - 4 > 8
          ? { left, bottom: window.innerHeight - box.top + 4 }
          : { left, top: Math.max(8, over ? window.innerHeight - menu.offsetHeight - 8 : box.bottom + 4) },
      );
    };
    put();
    (menu.querySelector<HTMLElement>("input") ?? menu.querySelector<HTMLElement>('[role="menuitem"]'))?.focus({ preventScroll: true });
    // The keyboard of a phone goes away when the menu opens, and what it hangs from moves.
    window.visualViewport?.addEventListener("resize", put);
    return () => window.visualViewport?.removeEventListener("resize", put);
  }, [at]);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) onClose();
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("hashchange", onClose);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("hashchange", onClose);
    };
  }, [onClose]);

  const words = q.trim().toLowerCase();
  const shown = entries.filter((e) => {
    if (!e) return false;
    if (!isAction(e)) return !words;
    return words ? `${e.label} ${e.detail ?? ""}`.toLowerCase().includes(words) : !e.hidden;
  });

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const items = [...e.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]')];
    if (e.key === "Escape") {
      e.stopPropagation();
      // Unhandled, it would close the dialog the menu is in as well.
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : items.length - 1;
      items[(items.indexOf(document.activeElement as HTMLElement) + step + items.length) % items.length]?.focus();
    } else if (e.key === "Enter" && e.target instanceof HTMLInputElement) {
      e.preventDefault();
      items[0]?.click();
    }
  };

  return createPortal(
    <div
      ref={ref}
      className={cx("menu", !!(find || top) && "long", place.bottom !== undefined && "up")}
      role="menu"
      style={place}
      onKeyDown={onKeyDown}
    >
      {top}
      {find ? <input className="in" value={q} placeholder={find} aria-label={find} onChange={(e) => setQ(e.target.value)} /> : null}
      {heading ? <p>{heading}</p> : null}
      {shown.map((e, i) =>
        e === "-" ? (
          <hr key={i} />
        ) : isAction(e) ? (
          <button
            key={i}
            type="button"
            role="menuitem"
            className={e.bad ? "bad" : undefined}
            aria-current={e.on || undefined}
            onClick={() => {
              onClose();
              e.run();
            }}
          >
            {e.icon}
            <span className="x">
              <span className="el">{e.label}</span>
              {e.detail ? <small>{e.detail}</small> : null}
            </span>
            {e.on ? <Icon name="tick" /> : e.more ? <Icon name="chev" /> : null}
          </button>
        ) : (
          <p key={i}>{(e as { heading: string }).heading}</p>
        ),
      )}
      {words && !shown.length ? <p>无匹配结果</p> : null}
    </div>,
    // Beside an open dialog nothing can be clicked.
    (at instanceof HTMLElement && at.closest("dialog")) || document.body,
  );
}
