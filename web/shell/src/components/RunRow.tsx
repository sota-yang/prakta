import type { ReactNode } from "react";
import type { ActorRef, Glyph, SessionStatus } from "../api/types";
import { Aic } from "./Avatar";
import { StateGlyph } from "./StateGlyph";

/** One piece of work on its way: its state, who does it, what it is and what it is at. */
export function RunRow({
  state,
  actor,
  title,
  now,
  onClick,
}: {
  state?: SessionStatus | Glyph;
  actor?: ActorRef;
  title: ReactNode;
  now?: ReactNode;
  onClick?: () => void;
}) {
  return (
    <button type="button" className="runrow" onClick={onClick}>
      <StateGlyph state={state} />
      {actor ? <Aic actor={actor} /> : null}
      <span className="runtitle el">{title}</span>
      <span className="runnow el">{now}</span>
    </button>
  );
}
