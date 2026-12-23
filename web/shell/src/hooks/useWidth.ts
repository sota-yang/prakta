import { useEffect, useState } from "react";
import { WIDTH_CONST } from "../components/panePolicy";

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
  return { width, isMobile: width <= WIDTH_CONST.MOBILE };
}
