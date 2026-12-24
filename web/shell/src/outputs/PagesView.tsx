import type { ShapePages, ShapeSpot } from "../api/types";
import { cx } from "../ui/controls";

/** `第 2 页：价格表`, how a comment says where it points. */
const spotName = (page: number, spot: string) => `第 ${page + 1} 页：${spot}`;

/** A paged document. With `onSpot` the named places on a page can be pointed at. */
export function PagesView({
  shape,
  onSpot,
  picked,
}: {
  shape: ShapePages;
  onSpot?: (where: string, at: HTMLElement) => void;
  picked?: ReadonlySet<string>;
}) {
  return (
    <div className={cx("slides", onSpot && "marking")}>
      {shape.pages.map((page, i) => (
        <section key={i} aria-label={`第 ${i + 1} 页${page.title ? `：${page.title}` : ""}`} style={{ aspectRatio: String(shape.ratio ?? 16 / 9) }}>
          {page.image ? <img src={page.image} alt="" /> : null}
          {page.spots.map((s) => (
            <Spot key={s.name} spot={s} drawn={!page.image} where={spotName(i, s.name)} onSpot={onSpot} picked={picked} />
          ))}
          <small>{i + 1}</small>
        </section>
      ))}
      {shape.note ? <p className="hint">{shape.note}</p> : null}
    </div>
  );
}

const share = (n: number) => `${n * 100}%`;

function Spot({
  spot,
  drawn,
  where,
  onSpot,
  picked,
}: {
  spot: ShapeSpot;
  /** The page has no picture, so its parts are drawn here. */
  drawn: boolean;
  where: string;
  onSpot?: (where: string, at: HTMLElement) => void;
  picked?: ReadonlySet<string>;
}) {
  const place = { left: share(spot.x), top: share(spot.y), width: share(spot.width), height: share(spot.height) };
  const inside = drawn ? (
    spot.image ? (
      <img src={spot.image} alt={spot.text ?? ""} />
    ) : (
      <span style={{ fontSize: spot.size ? `${spot.size * 100}cqh` : undefined, fontWeight: spot.bold ? 600 : undefined }}>{spot.text}</span>
    )
  ) : null;
  const name = cx("spot", picked?.has(where) && "sel");
  return onSpot ? (
    <button type="button" className={name} style={place} aria-label={`在${where}添加批注`} onClick={(e) => onSpot(where, e.currentTarget)}>
      {inside}
    </button>
  ) : (
    <div className={name} style={place}>
      {inside}
    </div>
  );
}
