import { useEffect, useSyncExternalStore } from "react";
import { useMarkRead } from "../api/queries";
import type { Session } from "../api/types";

function subscribeVisibility(onChange: () => void) {
  document.addEventListener("visibilitychange", onChange);
  return () => document.removeEventListener("visibilitychange", onChange);
}

const pageVisible = () => document.visibilityState === "visible";

/** A conversation counts as read while it is on screen, also when something new arrives there. */
export function useReadOnScreen(session: Session | undefined): void {
  const visible = useSyncExternalStore(subscribeVisibility, pageVisible, () => true);
  const { mutate } = useMarkRead();
  const id = session?.unread ? session.id : undefined;
  useEffect(() => {
    if (visible && id) mutate({ sessionId: id, read: true });
  }, [visible, id, mutate]);
}
