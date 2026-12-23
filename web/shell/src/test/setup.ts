import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// The default second is not enough on a machine running other gates beside this one.
configure({ asyncUtilTimeout: 5000 });

// Vitest runs without globals; RTL's auto-cleanup only registers when
// afterEach is global, so wire it explicitly.
afterEach(() => {
  cleanup();
  localStorage.clear();
});

// jsdom lacks matchMedia; the theme/breakpoint hooks use it indirectly.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }) as unknown as MediaQueryList;
}

// jsdom does not implement window.confirm; destructive-flow tests assume yes.
window.confirm = () => true;

// jsdom does not implement scrollIntoView.
Element.prototype.scrollIntoView = () => {};

// jsdom lacks layout: CodeMirror selection/line measurement calls
// Range#getClientRects, which is undefined there. Empty list makes CM's
// coords lookup return null instead of throwing (real browsers have rects).
if (typeof Range !== "undefined" && typeof Range.prototype.getClientRects !== "function") {
  Range.prototype.getClientRects = (() => []) as unknown as typeof Range.prototype.getClientRects;
}
