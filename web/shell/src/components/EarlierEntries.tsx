import { useLayoutEffect, useRef } from "react";
import { useOlderEntries } from "../api/queries";
import { useShell } from "../app/shellContext";
import { GhostButton } from "./controls";

/**
 * "更早的消息" above a timeline that does not start at the session's first
 * entry: prepends the page before it without moving what is on screen.
 */
export function EarlierEntries({ sessionId, oldestId }: { sessionId: string; oldestId: string | undefined }) {
  const shell = useShell();
  const { cursor, load } = useOlderEntries(sessionId);
  const ref = useRef<HTMLDivElement>(null);
  const anchor = useRef<{ el: HTMLElement; height: number; top: number } | null>(null);

  // Keyed on the oldest entry the timeline renders: the cursor can commit first.
  useLayoutEffect(() => {
    const a = anchor.current;
    if (!a) return;
    anchor.current = null;
    a.el.scrollTop = a.top + (a.el.scrollHeight - a.height);
  }, [oldestId]);

  if (!cursor) return null;
  const onLoad = () =>
    load.mutate(
      {
        before: cursor,
        beforePrepend: () => {
          const el = ref.current?.closest<HTMLElement>(".body");
          if (el) anchor.current = { el, height: el.scrollHeight, top: el.scrollTop };
        },
      },
      { onError: () => shell.toast("加载更早的消息失败，请重试") },
    );
  return (
    <div className="earlier" ref={ref}>
      <GhostButton onClick={onLoad} disabled={load.isPending}>
        {load.isPending ? "加载中…" : "更早的消息"}
      </GhostButton>
    </div>
  );
}
