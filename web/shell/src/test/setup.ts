import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// The default second is not enough on a machine running other gates beside this one.
configure({ asyncUtilTimeout: 5000, getElementError: (message) => new Error(message?.split("\n\n")[0]) });

// Vitest runs without globals; RTL's auto-cleanup only registers when
// afterEach is global, so wire it explicitly.
afterEach(() => {
  cleanup();
  localStorage.clear();
});

// jsdom has no layout: widths come from `innerWidth`, which `renderApp` sets.
window.matchMedia = (query: string) => {
  const widest = /max-width:\s*(\d+)px/.exec(query);
  return {
    matches: !!widest && window.innerWidth <= Number(widest[1]),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  } as unknown as MediaQueryList;
};

// jsdom does not implement window.confirm; destructive-flow tests assume yes.
window.confirm = () => true;

// jsdom draws nothing; xterm and CodeMirror only ask for a context to measure with.
HTMLCanvasElement.prototype.getContext = () => null;

// jsdom does not implement scrollIntoView.
Element.prototype.scrollIntoView = () => {};

// jsdom has no layout: a Range has no boxes, and CodeMirror's coordinate
// lookup then answers null instead of throwing.
Range.prototype.getClientRects = (() => []) as unknown as typeof Range.prototype.getClientRects;
Range.prototype.getBoundingClientRect = () => new DOMRect();
