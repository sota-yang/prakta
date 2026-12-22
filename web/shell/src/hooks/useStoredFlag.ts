import { useCallback, useState } from "react";

/** A per-browser on/off preference kept in localStorage. */
export function readStoredFlag(key: string, fallback: boolean): boolean {
  const raw = typeof localStorage !== "undefined" ? localStorage.getItem(key) : null;
  return raw === "on" ? true : raw === "off" ? false : fallback;
}

export function useStoredFlag(key: string, fallback: boolean): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => readStoredFlag(key, fallback));
  const set = useCallback(
    (next: boolean) => {
      localStorage.setItem(key, next ? "on" : "off");
      setOn(next);
    },
    [key],
  );
  return [on, set];
}
