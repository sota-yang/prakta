import { useEffect } from "react";
import { useMarkRead } from "../api/queries";
import type { Session } from "../api/types";
import { usePageVisible } from "../hooks/usePageVisible";

/** A conversation counts as read while it is on screen, also when something new arrives there. */
export function useReadOnScreen(session: Session | undefined): void {
  const visible = usePageVisible();
  const { mutate } = useMarkRead();
  const id = session?.unread ? session.id : undefined;
  useEffect(() => {
    if (visible && id) mutate({ sessionId: id, read: true });
  }, [visible, id, mutate]);
}
