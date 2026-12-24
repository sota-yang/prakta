import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../icons";
import { Button } from "../ui/controls";

/** A place the owner pointed at, and where on screen it is. */
export interface Spot {
  place: string;
  path?: string;
  /** Lower left of it. */
  x: number;
  y: number;
}

/**
 * Takes what the owner has to say about a place. `asking` shows a small button
 * first, for places that were only selected and maybe not to say anything.
 */
export function NoteBox({
  spot,
  asking,
  onWriting,
  onAdd,
  onClose,
}: {
  spot: Spot;
  asking?: boolean;
  /** Whether something is written that is not added yet. */
  onWriting?: (on: boolean) => void;
  onAdd: (text: string) => void;
  onClose: () => void;
}) {
  const [open, setOpen] = useState(!asking);
  const [text, setText] = useState("");
  const [place, setPlace] = useState({ left: spot.x, top: spot.y });
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const box = ref.current?.firstElementChild as HTMLElement | null;
    if (!box) return;
    setPlace({
      left: Math.max(8, Math.min(spot.x, window.innerWidth - box.offsetWidth - 12)),
      top: Math.max(8, Math.min(spot.y + 8, window.innerHeight - box.offsetHeight - 12)),
    });
    box.querySelector("textarea")?.focus({ preventScroll: true });
  }, [open, spot]);

  const writing = !!text.trim();
  useEffect(() => {
    onWriting?.(writing);
    return () => onWriting?.(false);
  }, [onWriting, writing]);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node) && !text.trim()) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose, text]);

  const add = () => {
    if (!text.trim()) return;
    onAdd(text.trim());
    onClose();
  };
  return createPortal(
    <div id="note" ref={ref}>
      {open ? (
        <form
          className="nbox"
          style={place}
          aria-label={`对「${spot.place}」的意见`}
          onSubmit={(e) => {
            e.preventDefault();
            add();
          }}
        >
          <small className="el">{spot.place}</small>
          <textarea
            rows={2}
            placeholder="这里怎么改"
            aria-label="这里怎么改"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
              e.preventDefault();
              add();
            }}
          />
          <div className="acts r">
            <Button kind="quiet" onClick={onClose}>
              算了
            </Button>
            <Button kind="pri" submit disabled={!text.trim()}>
              加上
            </Button>
          </div>
        </form>
      ) : (
        <button type="button" className="nask" style={place} onClick={() => setOpen(true)}>
          <Icon name="edit" />
          写意见
        </button>
      )}
    </div>,
    document.body,
  );
}
