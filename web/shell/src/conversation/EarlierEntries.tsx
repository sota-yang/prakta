import { useLayoutEffect, useRef } from "react";
import { useOlderEntries } from "../api/queries";
import { useShell } from "../frame/shell";
import { Button } from "../ui/controls";

/** Loads the page before the first entry without moving what is on screen. */
export function EarlierEntries({ sessionId, oldestId }: { sessionId: string; oldestId: string | undefined }) {
  const shell = useShell();
  const { cursor, load } = useOlderEntries(sessionId);
  const ref = useRef<HTMLDivElement>(null);
  const before = useRef<{ list: HTMLElement; height: number; top: number } | null>(null);

  useLayoutEffect(() => {
    const was = before.current;
    if (!was) return;
    before.current = null;
    was.list.scrollTop = was.top + was.list.scrollHeight - was.height;
  }, [oldestId]);

  if (!cursor) return null;
  const more = () =>
    load.mutate(
      {
        before: cursor,
        beforePrepend: () => {
          const list = ref.current?.closest<HTMLElement>("[data-thread]");
          if (list) before.current = { list, height: list.scrollHeight, top: list.scrollTop };
        },
      },
      { onError: (error) => shell.failed(error, "没取到更早的消息，请重试") },
    );
  return (
    <div className="earlier" ref={ref}>
      <Button kind="quiet" busy={load.isPending} onClick={more}>
        更早的消息
      </Button>
    </div>
  );
}
