import { useCallback, useSyncExternalStore } from "react";

/**
 * Composer drafts by key, kept outside React state: a keystroke re-renders
 * only the components reading that key, not the shell around them.
 */
export class DraftStore {
  private values = new Map<string, string>();
  private listeners = new Map<string, Set<() => void>>();

  get(key: string): string {
    return this.values.get(key) ?? "";
  }

  has(key: string): boolean {
    return this.values.has(key);
  }

  delete(key: string): void {
    if (!this.values.delete(key)) return;
    for (const listener of [...(this.listeners.get(key) ?? [])]) listener();
  }

  set(key: string, value: string): void {
    if (this.has(key) && this.get(key) === value) return;
    this.values.set(key, value);
    for (const listener of [...(this.listeners.get(key) ?? [])]) listener();
  }

  subscribe(key: string, listener: () => void): () => void {
    let set = this.listeners.get(key);
    if (!set) this.listeners.set(key, (set = new Set()));
    set.add(listener);
    return () => set.delete(listener);
  }
}

/** Puts an example into a draft: in place of another example, but under the owner's own words. */
export function addExample(store: DraftStore, key: string, example: string, examples: readonly string[]) {
  const typed = store.get(key).trimEnd();
  store.set(key, typed && !examples.includes(typed) ? `${typed}\n${example}` : example);
}

/** The draft under `key` and its setter; re-renders when that draft changes. */
export function useDraft(store: DraftStore, key: string): [string, (value: string) => void] {
  const subscribe = useCallback((listener: () => void) => store.subscribe(key, listener), [store, key]);
  const value = useSyncExternalStore(subscribe, () => store.get(key));
  const set = useCallback((next: string) => store.set(key, next), [store, key]);
  return [value, set];
}
