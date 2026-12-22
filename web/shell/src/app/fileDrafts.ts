import type { DraftStore } from "./drafts";

/**
 * File editor buffers live outside the active-route component: the centre
 * renders only the active tab, so a local useState would be lost on tab switch.
 * Keys are namespaced by the canonical `wf:` tab key and cleared only on save,
 * discard, or tab close — never on unmount (unmount == switching tabs).
 */
export const fileDraftKey = (tabKey: string) => `file-draft:${tabKey}`;
export const fileBaseKey = (tabKey: string) => `file-base-sha:${tabKey}`;

export function readFileDraft(store: DraftStore, tabKey: string): string | null {
  return store.has(fileDraftKey(tabKey)) ? store.get(fileDraftKey(tabKey)) : null;
}

export function readFileBase(store: DraftStore, tabKey: string): string | null {
  return store.has(fileBaseKey(tabKey)) ? store.get(fileBaseKey(tabKey)) || null : null;
}

export function writeFileDraft(store: DraftStore, tabKey: string, text: string, baseSha?: string | null): void {
  store.set(fileDraftKey(tabKey), text);
  if (baseSha) store.set(fileBaseKey(tabKey), baseSha);
}

export function clearFileDraft(store: DraftStore, tabKey: string): void {
  store.delete(fileDraftKey(tabKey));
  store.delete(fileBaseKey(tabKey));
}
