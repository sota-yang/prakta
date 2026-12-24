import { useEffect, useRef, useState } from "react";

/** `value`, but changing at most once in `ms`; what comes in between is left out, except the last. */
export function useAtMostEvery<T>(value: T, ms: number): T {
  const [shown, setShown] = useState(value);
  const changed = useRef(0);
  useEffect(() => {
    if (Object.is(value, shown)) return;
    const timer = setTimeout(
      () => {
        changed.current = Date.now();
        setShown(value);
      },
      Math.max(0, changed.current + ms - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [ms, shown, value]);
  return shown;
}
