import { useRef, useSyncExternalStore, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";

/** The left column, and the right one for a list and for reading. */
type Column = "side" | "pane" | "wide";

const COLUMNS: Record<Column, { label: string; own: number; min: number; max: number }> = {
  side: { label: "左栏宽度", own: 276, min: 220, max: 440 },
  pane: { label: "右栏宽度", own: 400, min: 320, max: 1200 },
  wide: { label: "右栏宽度", own: 680, min: 360, max: 1600 },
};
const STEP = 24;
const keyOf = (column: Column) => `prakta-width-${column}`;

const heard = new Set<() => void>();
const listen = (tell: () => void) => {
  heard.add(tell);
  return () => void heard.delete(tell);
};

/** What the owner made a column's width; undefined while it has its own. */
function useColumnWidth(column: Column): number | undefined {
  return useSyncExternalStore(listen, () => Number(localStorage.getItem(keyOf(column))) || undefined);
}

function setColumnWidth(column: Column, width: number | undefined) {
  if (width === undefined) localStorage.removeItem(keyOf(column));
  else localStorage.setItem(keyOf(column), String(width));
  heard.forEach((tell) => tell());
}

/** The variable of `frame.css` that holds it, and its value: the right column leaves room for the page. */
const styled = (column: Column, width: number): [string, string] =>
  column === "side" ? ["--side-w", `${width}px`] : ["--pane-w", `max(${COLUMNS.pane.min}px,min(${width}px,var(--room)))`];

/** For the element that has the left column, or for the right column. */
export function useColumnStyle(column: Column): CSSProperties | undefined {
  const width = useColumnWidth(column);
  return width === undefined ? undefined : (Object.fromEntries([styled(column, width)]) as CSSProperties);
}

/**
 * The edge of a column. Dragged, or moved with the arrow keys, it changes the
 * width; a double click gives the column its own again. It stands in the
 * column, whose styled element is the closest `[data-sized]`.
 */
export function ColumnEdge({ column }: { column: Column }) {
  const { label, own, min, max } = COLUMNS[column];
  const width = useColumnWidth(column);
  const from = useRef<{ x: number; width: number; to: number } | null>(null);
  // Right of the left column, left of the right one.
  const way = column === "side" ? 1 : -1;
  const within = (value: number) => Math.round(Math.min(max, Math.max(min, value)));
  const shown = (edge: HTMLElement) => Math.round(edge.parentElement!.getBoundingClientRect().width) - (column === "side" ? 0 : 10);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.focus();
    e.currentTarget.setPointerCapture(e.pointerId);
    const start = shown(e.currentTarget);
    from.current = { x: e.clientX, width: start, to: start };
    document.documentElement.classList.add("sizing");
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const at = from.current;
    if (!at) return;
    at.to = within(at.width + way * (e.clientX - at.x));
    // Not through React: a long conversation would be drawn again for every step.
    e.currentTarget.closest<HTMLElement>("[data-sized]")!.style.setProperty(...styled(column, at.to));
  };
  const onDone = (e: PointerEvent<HTMLDivElement>) => {
    const at = from.current;
    from.current = null;
    document.documentElement.classList.remove("sizing");
    // What there was room for, so that the way back does not begin with nothing happening.
    if (at && at.to !== at.width) setColumnWidth(column, within(Math.min(at.to, shown(e.currentTarget))));
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const by = { ArrowLeft: -STEP, ArrowRight: STEP }[e.key];
    if (by === undefined) return;
    e.preventDefault();
    setColumnWidth(column, within((width ?? (shown(e.currentTarget) > min ? shown(e.currentTarget) : own)) + way * by));
  };
  return (
    <div
      className="edge"
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={width ?? own}
      title="拖动调整宽度，双击恢复"
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onDone}
      onPointerCancel={onDone}
      onKeyDown={onKeyDown}
      onDoubleClick={() => setColumnWidth(column, undefined)}
    />
  );
}
