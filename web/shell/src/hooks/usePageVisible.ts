import { useSyncExternalStore } from "react";

function subscribe(onChange: () => void) {
  document.addEventListener("visibilitychange", onChange);
  return () => document.removeEventListener("visibilitychange", onChange);
}

/** Whether the owner can see the page: not in a tab behind others. */
export const usePageVisible = () => useSyncExternalStore(subscribe, () => document.visibilityState === "visible", () => true);
