import { useCallback, useLayoutEffect, useRef, useState } from "react";

/**
 * Preserves the prototype's scroll semantics across updates:
 * - first mount of a conversation scrolls to bottom;
 * - if the user was within `threshold` px of the bottom, stay pinned;
 * - otherwise keep the previous scrollTop.
 *
 * The element keeps a stable React key/identity so updates never remount it.
 */
export function useScrollPin(opts?: {
  /** Re-pin on these values changing (e.g. streamed text length). */
  deps?: ReadonlyArray<unknown>;
  threshold?: number;
  /** When false, never force a first-paint scroll (raw views etc.). */
  pinOnMount?: boolean;
}) {
  const { deps = [], threshold = 40, pinOnMount = true } = opts ?? {};
  const ref = useRef<HTMLDivElement | null>(null);
  const atBottom = useRef(true);
  const mounted = useRef(false);
  const [pinned, setPinned] = useState(true);

  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    atBottom.current = distance <= threshold;
    setPinned(atBottom.current);
  }, [threshold]);

  const scrollToBottom = useCallback((smooth = false) => {
    const el = ref.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }, []);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!mounted.current) {
      mounted.current = true;
      if (pinOnMount) el.scrollTop = el.scrollHeight;
    } else if (atBottom.current) {
      el.scrollTop = el.scrollHeight;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { ref, pinned, measure, scrollToBottom };
}
