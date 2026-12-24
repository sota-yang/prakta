import { useCallback, useRef, useState, type ReactNode } from "react";
import { NoteBox, type Spot } from "./NoteBox";

/** Asks what there is to say about a place. What is being written about one place is finished before the next. */
export function useNoteBox(onAdd: (spot: Spot, text: string) => void): {
  point: (spot: Spot) => void;
  /** `asking`: see `NoteBox`. */
  box: (asking?: boolean) => ReactNode;
} {
  const [spot, setSpot] = useState<Spot | null>(null);
  const close = useCallback(() => setSpot(null), []);
  const written = useRef(false);
  const onWriting = useCallback((on: boolean) => void (written.current = on), []);
  const point = useCallback((next: Spot) => {
    if (!written.current) setSpot(next);
  }, []);
  const box = (asking?: boolean) =>
    spot ? (
      <NoteBox
        // Another place is another note.
        key={`${spot.path ?? ""}\n${spot.place}\n${spot.x},${spot.y}`}
        spot={spot}
        asking={asking}
        onWriting={onWriting}
        onAdd={(text) => onAdd(spot, text)}
        onClose={close}
      />
    ) : null;
  return { point, box };
}
