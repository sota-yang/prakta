import { useCallback, useEffect, useLayoutEffect, useRef } from "react";

const NEAR = 40;

const near = (el: HTMLElement) => el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR;

/**
 * Keeps a growing list at its end while the reader is there, and where it is
 * while they read further up. It starts at the end. What the reader unfolds
 * stays where it is. The list is the first child of what scrolls.
 */
export function useScrollPin(grew: unknown) {
  const ref = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const seen = useRef({ top: 0, height: 0 });
  const pin = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    if (atEnd.current) el.scrollTop = el.scrollHeight;
    seen.current = { top: el.scrollTop, height: el.scrollHeight };
  }, []);
  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const { top, height } = seen.current;
    if (near(el)) atEnd.current = true;
    // This may be told late, of our own scrolling, when the list has grown again:
    // only a reader moves up in a list that stays as high as it was.
    else if (el.scrollTop < top - 1 && el.scrollHeight === height) atEnd.current = false;
    seen.current = { top: el.scrollTop, height: el.scrollHeight };
  }, []);
  useLayoutEffect(pin, [grew, pin]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const unfold = (e: MouseEvent) => {
      if ((e.target as Element).closest("[aria-expanded]")) atEnd.current = false;
    };
    el.addEventListener("click", unfold);
    // A picture has no height until it is there, and the keyboard of a phone takes room.
    const sized =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            pin();
            if (near(el)) atEnd.current = true;
          });
    sized?.observe(el);
    if (el.firstElementChild) sized?.observe(el.firstElementChild);
    return () => {
      el.removeEventListener("click", unfold);
      sized?.disconnect();
    };
  }, [pin]);
  return { ref, measure };
}
