import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

export interface PaletteItem {
  /** The destination, for de-duplication; titles alone are not unique. */
  id?: string;
  group: string;
  icon: ReactNode;
  label: string;
  mono?: boolean;
  right?: string;
  hay: string;
  top?: boolean;
  onPick: () => void;
}

/**
 * Search palette (`#ov > .scrim + .pal`): 620px dialog, top 14vh, group
 * labels, ↑/↓ wrap, Enter picks, Esc/scrim closes.
 */
export function Palette({
  items,
  initialQuery = "",
  onClose,
  onQuery,
  placeholder = "找对话、分支、Bot",
}: {
  items: PaletteItem[];
  initialQuery?: string;
  onClose: () => void;
  /** Reports the typed query (for server-side search results). */
  onQuery?: (q: string) => void;
  placeholder?: string;
}) {
  const [query, setQuery] = useState(initialQuery);
  const [sel, setSel] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    returnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => {
      if (returnFocusRef.current?.isConnected) returnFocusRef.current.focus();
    };
  }, []);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.setSelectionRange(initialQuery.length, initialQuery.length);
  }, [initialQuery]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matched = q
      ? items.filter((x) => x.hay.toLowerCase().includes(q))
      : items.filter((x) => x.top);
    // One row per destination among the rows that match; earlier rows win.
    // Deduplicating before matching could drop the only row that matches.
    // Rows without an id (files named alike) are all kept.
    const seen = new Set<string>();
    const all = matched.filter((x) => {
      if (!x.id) return true;
      if (seen.has(x.id)) return false;
      seen.add(x.id);
      return true;
    });
    return all.slice(0, 40);
  }, [items, query]);

  // Selection resets when the query changes (done in the input handler below
  // rather than a synchronous effect setState).
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(".it.sel");
    el?.scrollIntoView({ block: "nearest" });
  }, [sel, filtered.length]);

  const pick = useCallback(
    (i: number) => {
      const item = filtered[i];
      if (!item) return;
      onClose();
      item.onPick();
    },
    [filtered, onClose],
  );

  return createPortal(
    <div className="open" id="ov">
      <div className="scrim" onClick={onClose} />
      <div className="pal" role="dialog" aria-label="搜索">
        <input
          ref={inputRef}
          placeholder={placeholder}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setSel(0);
            onQuery?.(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setSel((s) => (filtered.length ? (s + 1) % filtered.length : 0));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setSel((s) => (filtered.length ? (s - 1 + filtered.length) % filtered.length : 0));
            } else if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              pick(sel);
            } else if (e.key === "Escape") {
              onClose();
            }
          }}
        />
        <div className="list" id="pall" ref={listRef}>
          {filtered.length === 0 ? (
            <div className="none">无结果</div>
          ) : (
            filtered.map((x, i) => {
              const prevGroup = filtered[i - 1]?.group;
              return (
                <PaletteRow
                  key={`${x.group}-${x.label}-${i}`}
                  item={x}
                  selected={i === sel}
                  showGroup={x.group !== prevGroup}
                  onHover={() => setSel(i)}
                  onClick={() => pick(i)}
                />
              );
            })
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

function PaletteRow({
  item,
  selected,
  showGroup,
  onHover,
  onClick,
}: {
  item: PaletteItem;
  selected: boolean;
  showGroup: boolean;
  onHover: () => void;
  onClick: () => void;
}) {
  return (
    <>
      {showGroup ? <div className="g">{item.group}</div> : null}
      <button type="button" className={`it${selected ? " sel" : ""}`} onMouseEnter={onHover} onClick={onClick}>
        {item.icon}
        <span className={`nm${item.mono ? " mono" : ""}`}>{item.label}</span>
        {item.right ? <span className="r">{item.right}</span> : null}
      </button>
    </>
  );
}
