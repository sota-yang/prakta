// Movement says what changed: rows slide to their new place, new ones fade in,
// a decision leaves once it is made.
import { useLayoutEffect, useRef, type RefObject } from "react";

const EASE = "cubic-bezier(.22,1,.36,1)";

/** Off when the owner switched it off or the system asks for less of it. */
function moves(): boolean {
  return (
    typeof Element.prototype.animate === "function" &&
    !document.documentElement.classList.contains("still") &&
    !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Children marked `data-row="<key>"` slide from where they were at the last
 * render; ones that were not there fade in. Places are measured against the
 * list itself, so scrolling counts as no movement.
 */
export function useSlidingRows<T extends HTMLElement>(): RefObject<T | null> {
  const ref = useRef<T>(null);
  const places = useRef<Map<string, number> | null>(null);
  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    const top = list.getBoundingClientRect().top;
    const before = places.current;
    const now = new Map<string, number>();
    const rows = [...list.querySelectorAll<HTMLElement>("[data-row]")];
    for (const row of rows) now.set(row.dataset.row!, row.getBoundingClientRect().top - top);
    places.current = now;
    if (!before || !moves()) return;
    for (const row of rows) {
      const was = before.get(row.dataset.row!);
      const is = now.get(row.dataset.row!)!;
      if (was === undefined) {
        row.animate([{ opacity: 0, transform: "translateY(-8px)" }, { opacity: 1, transform: "none" }], { duration: 360, easing: EASE });
      } else if (Math.abs(was - is) > 1 && Math.abs(was - is) < 700) {
        row.animate([{ transform: `translateY(${was - is}px)` }, { transform: "none" }], { duration: 380, easing: EASE });
      }
    }
  });
  return ref;
}

/** Lets an answered card leave; the returned call brings it back when the answer did not go through. */
export function leave(card: HTMLElement | null | undefined): () => void {
  if (!card || !moves()) return () => undefined;
  const height = `${card.offsetHeight}px`;
  const animation = card.animate(
    [
      { height, opacity: 1, transform: "none", overflow: "hidden" },
      { height, opacity: 0, transform: "translateX(28px)", overflow: "hidden", offset: 0.5 },
      { height: "0px", opacity: 0, transform: "translateX(28px)", overflow: "hidden" },
    ],
    { duration: 360, easing: "ease-in-out", fill: "forwards" },
  );
  return () => animation.cancel();
}
