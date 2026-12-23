import { useCallback, useLayoutEffect, useRef } from "react";

const NEAR = 40;

/**
 * Keeps a growing list at its end while the reader is there, and where it is
 * while they read further up. It starts at the end.
 */
export function useScrollPin(grew: unknown) {
  const ref = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const measure = useCallback(() => {
    const el = ref.current;
    if (el) atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR;
  }, []);
  useLayoutEffect(() => {
    const el = ref.current;
    if (el && atEnd.current) el.scrollTop = el.scrollHeight;
  }, [grew]);
  return { ref, measure };
}
