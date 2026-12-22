import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

/** Bottom-centre toast (`#toast.show`), 2 s, matching prototype `toast()`. */
export function Toast({ message }: { message: string | null }) {
  // Adjust state during render when a new message arrives (React's derived
  // state pattern), then arm the hide timer in an effect.
  const [shown, setShown] = useState<string | null>(message);
  const [current, setCurrent] = useState<string | null>(message);
  if (message !== current) {
    setCurrent(message);
    setShown(message);
  }

  useEffect(() => {
    if (!shown) return;
    const t = window.setTimeout(() => setShown(null), 2000);
    return () => window.clearTimeout(t);
  }, [shown]);

  if (!shown) return null;
  return createPortal(
    <div id="toast" className="show" role="status">
      {shown}
    </div>,
    document.body,
  );
}

/** Minimal toast controller for gallery/app state. */
export function useToast() {
  const [message, setMessage] = useState<string | null>(null);
  return { message, toast: setMessage };
}
