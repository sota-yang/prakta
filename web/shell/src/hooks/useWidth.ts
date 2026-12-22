import { useEffect, useState } from "react";

/** Breakpoints named exactly as the prototype's magic numbers. */
export const WIDTH = {
  /** <= 820: mobile layout (drawer, sheet, one column). */
  MOBILE: 820,
  /** Split opens only at >= 1100 (below it opens as a tab). */
  SPLIT: 1100,
  /** Worker/agent sessions auto-open the right pane at >= 1180. */
  PANE: 1180,
  /** Split and right pane coexist only at >= 1560. */
  SPLIT_PANE: 1560,
} as const;

export function useViewportWidth(): number {
  const [width, setWidth] = useState(() =>
    typeof window === "undefined" ? 1440 : window.innerWidth,
  );
  useEffect(() => {
    let raf = 0;
    const onResize = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setWidth(window.innerWidth));
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      cancelAnimationFrame(raf);
    };
  }, []);
  return width;
}

export function useBreakpoints() {
  const width = useViewportWidth();
  return {
    width,
    isMobile: width <= WIDTH.MOBILE,
    canSplit: width >= WIDTH.SPLIT,
    canAutoPane: width >= WIDTH.PANE,
    canCoexist: width >= WIDTH.SPLIT_PANE,
  };
}
