import { useEffect } from "react";

/** Less than this is a bar of the browser coming or going, not a keyboard. */
const KEYBOARD = 120;

/**
 * Safari lays its keyboard over the page and moves the page up under it; only
 * the visual viewport tells. While a keyboard is up, `--seen` and `--seen-top`
 * say how much of the page is seen, and where.
 */
export function useKeyboardRoom() {
  useEffect(() => {
    const seen = window.visualViewport;
    if (!seen) return;
    const root = document.documentElement;
    const fit = () => {
      const up = root.clientHeight - seen.height * seen.scale > KEYBOARD;
      root.toggleAttribute("data-keyboard", up);
      if (up) {
        root.style.setProperty("--seen", `${seen.height}px`);
        root.style.setProperty("--seen-top", `${seen.offsetTop}px`);
      } else {
        root.style.removeProperty("--seen");
        root.style.removeProperty("--seen-top");
      }
    };
    fit();
    seen.addEventListener("resize", fit);
    seen.addEventListener("scroll", fit);
    return () => {
      seen.removeEventListener("resize", fit);
      seen.removeEventListener("scroll", fit);
    };
  }, []);
}
