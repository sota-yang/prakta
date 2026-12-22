import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";
import { useMarkRead, useSessions, useTree } from "../api/queries";
import type { Session, Tree } from "../api/types";

function subscribeVisibility(onChange: () => void) {
  document.addEventListener("visibilitychange", onChange);
  return () => document.removeEventListener("visibilitychange", onChange);
}

export function usePageVisible(): boolean {
  return useSyncExternalStore(
    subscribeVisibility,
    () => document.visibilityState === "visible",
    () => true,
  );
}

/** Unread per the sessions index or the tree (the index holds today's sessions, the tree the listed ones). */
function isUnread(id: string, index: Session[] | undefined, tree: Tree | undefined): boolean {
  if (index?.find((s) => s.id === id)?.unread) return true;
  for (const a of tree?.agents ?? []) {
    if (a.agent.dm_session_id === id ? a.dm_unread : a.sessions.some((s) => s.id === id && s.unread)) return true;
  }
  return !!tree?.projects.some((p) =>
    p.branches.some((b) => (b.sessions ?? (b.session ? [b.session] : [])).some((s) => s.id === id && s.unread)),
  );
}

export interface ReadState {
  /** The owner's explicit 标为已读 / 标为未读. */
  mark: (sessionId: string, read: boolean) => void;
  /** On screen and read as it changes, so its row need not flash bold meanwhile. */
  onScreen: (sessionId: string) => boolean;
}

/**
 * Marks the conversations on screen (main and split pane) read while the page
 * is visible, and again whenever they turn unread while still on screen. One
 * the owner marks unread while it is on screen stays unread until reopened.
 */
export function useReadState(shown: ReadonlyArray<string | null | undefined>, onError?: () => void): ReadState {
  const { data: index } = useSessions();
  const { data: tree } = useTree();
  // One promise per call: mutate()'s callbacks fire for the latest call only.
  const { mutateAsync } = useMarkRead();
  const visible = usePageVisible();
  const key = shown.filter((id): id is string => !!id).join("\n");
  const current = useRef<string[]>([]);
  const held = useRef(new Set<string>());
  const pending = useRef(new Set<string>());
  const errorRef = useRef(onError);

  useEffect(() => {
    errorRef.current = onError;
  });

  useEffect(() => {
    const now = key ? key.split("\n") : [];
    current.current = now;
    for (const id of held.current) if (!now.includes(id)) held.current.delete(id);
  }, [key]);

  useEffect(() => {
    if (!visible) return;
    for (const id of key ? key.split("\n") : []) {
      if (held.current.has(id) || pending.current.has(id) || !isUnread(id, index?.items, tree)) continue;
      pending.current.add(id);
      mutateAsync({ sessionId: id, read: true })
        .catch(() => undefined)
        .finally(() => pending.current.delete(id));
    }
  }, [visible, key, index, tree, mutateAsync]);

  const mark = useCallback(
    (sessionId: string, read: boolean) => {
      if (read) held.current.delete(sessionId);
      else if (current.current.includes(sessionId)) held.current.add(sessionId);
      mutateAsync({ sessionId, read }).catch(() => errorRef.current?.());
    },
    [mutateAsync],
  );
  const onScreen = useCallback(
    (sessionId: string) => visible && key.split("\n").includes(sessionId) && !held.current.has(sessionId),
    [visible, key],
  );
  return { mark, onScreen };
}
