// The address names the page; what is open beside it is a parameter.
import { useSyncExternalStore } from "react";

export interface Route {
  /** `today` when the address is empty. */
  page: string;
  args: string[];
  params: URLSearchParams;
}

export function parseRoute(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const [path = "", query = ""] = raw.split(/\?(.*)/s);
  const [page, ...args] = path.split("/").filter(Boolean).map(decodeURIComponent);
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

/** Go to a page. `replace` leaves no step to come back to. */
export function go(to: string, { replace = false } = {}) {
  const hash = `#/${to}`;
  if (hash === window.location.hash) return;
  if (!replace) {
    window.location.hash = hash;
    return;
  }
  swap(hash, null);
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

/** Whether the address itself names what is open beside the page. */
export const namesPane = () => parseRoute(window.location.hash).params.has("open");

const inPane = () => (window.history.state as { pane?: boolean } | null)?.pane === true;

/**
 * Where the right column covers the page, opening it is a step of its own, so
 * that going back closes it instead of leaving the page.
 */
export const paneStep = {
  here: inPane,
  take: () => inPane() || window.history.pushState({ pane: true }, ""),
  /** False when there is no such step to undo. */
  undo: () => {
    if (!inPane()) return false;
    window.history.back();
    return true;
  },
};
