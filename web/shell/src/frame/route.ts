// The address names the page; what is open beside it is a parameter.
import { useSyncExternalStore } from "react";

export interface Route {
  /** `today` when the address is empty. */
  page: string;
  args: string[];
  params: URLSearchParams;
}

/** A part of an address, also one that was cut off or mistyped. */
function decoded(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const [path = "", query = ""] = raw.split(/\?(.*)/s);
  const [page, ...args] = path.split("/").filter(Boolean).map(decoded);
  return { page: page ?? "today", args, params: new URLSearchParams(query) };
}

const subscribe = (cb: () => void) => {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
};

let last: { hash: string; route: Route } | null = null;
function current(): Route {
  const { hash } = window.location;
  if (last?.hash !== hash) last = { hash, route: parseRoute(hash) };
  return last.route;
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, current);
}

/** `path("t", id)` with every part escaped; ids may hold slashes. */
export const path = (...parts: string[]) => parts.map(encodeURIComponent).join("/");

/** `to`, opened from what is shown now: its way back leads there again. */
export const fromHere = (to: string) => `${to}?from=${encodeURIComponent(window.location.hash.replace(/^#\/?/, ""))}`;

/** Sent when what the address names already is asked for again: the right column may be closed. */
export const PANE_ASKED = "prakta:pane-asked";

/** Go to a page. `replace` leaves no step to come back to. */
export function go(to: string, { replace = false } = {}) {
  const hash = `#/${to}`;
  const before = window.location.hash;
  if (hash === before) {
    if (namesPane(hash)) window.dispatchEvent(new Event(PANE_ASKED));
    return;
  }
  if (replace) {
    swap(hash, window.history.state);
    return;
  }
  window.location.hash = hash;
  // This step opened what is beside the page, so going back closes it.
  if (!namesPane(before) && namesPane(hash) && pageOf(before) === pageOf(hash)) window.history.replaceState(PANE_STEP, "");
}

function swap(hash: string, state: unknown) {
  window.history.replaceState(state, "", hash);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/** Change what is open beside the page: null closes. */
export function setParam(name: string, value: string | null) {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [where = "", query = ""] = raw.split(/\?(.*)/s);
  const params = new URLSearchParams(query);
  if (value === null) params.delete(name);
  else params.set(name, value);
  const text = params.toString();
  const hash = `#/${text ? `${where}?${text}` : where}`;
  if (hash !== window.location.hash) swap(hash, window.history.state);
}

/** How many parts of an address name the page itself; the next one is open beside it. */
const PAGE_PARTS: Record<string, number> = { r: 1, b: 2 };

/** Whether an address itself names what is open beside the page. */
export function namesPane(hash = window.location.hash): boolean {
  const { page, args, params } = parseRoute(hash);
  return params.has("open") || args.length > (PAGE_PARTS[page] ?? Infinity);
}

/** Remembers the page, and tells later whether the owner is still on it: an answer that took long leads nowhere else. */
export function stillHere(): () => boolean {
  const page = pageOf(window.location.hash);
  return () => pageOf(window.location.hash) === page;
}

/** An address without what is open beside the page. */
function pageOf(hash: string): string {
  const { page, args } = parseRoute(hash);
  return path(page, ...args.slice(0, PAGE_PARTS[page]));
}

const PANE_STEP = { pane: true };
const inPane = () => (window.history.state as { pane?: boolean } | null)?.pane === true;

/**
 * Where the right column covers the page, opening it is a step of its own, so
 * that going back closes it instead of leaving the page.
 */
export const paneStep = {
  here: inPane,
  take: () => inPane() || window.history.pushState(PANE_STEP, ""),
};
