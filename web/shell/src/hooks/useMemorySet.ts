import { useCallback, useState } from "react";

/**
 * A set of keys with add/remove/toggle, mirroring the prototype's module-level
 * OPENED/CLOSED Sets for work-block disclosure memory. The prototype keys
 * blocks as `sid:index`; live blocks default open unless closed, finished
 * blocks default closed unless opened.
 */
export function useMemorySet(initial: ReadonlySet<string> = new Set()) {
  const [values, setValues] = useState<ReadonlySet<string>>(initial);

  const add = useCallback((key: string) => {
    setValues((prev) => {
      if (prev.has(key)) return prev;
      const next = new Set(prev);
      next.add(key);
      return next;
    });
  }, []);

  const remove = useCallback((key: string) => {
    setValues((prev) => {
      if (!prev.has(key)) return prev;
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
  }, []);

  const toggle = useCallback(
    (key: string, open: boolean) => {
      if (open) add(key);
      else remove(key);
    },
    [add, remove],
  );

  const has = useCallback((key: string) => values.has(key), [values]);

  return { values, add, remove, toggle, has };
}
