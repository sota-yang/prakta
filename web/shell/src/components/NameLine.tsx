import type { ReactNode } from "react";
import { hueOf, type ActorRef } from "../api/types";
import { Aic, Pav } from "./Avatar";

/**
 * Name line (`.nl`): avatar + coloured name + time + extras. Consecutive
 * entries from the same speaker omit it via `showHead={false}`.
 */
export function NameLine({
  actor,
  time,
  extra,
  personName,
  variant,
}: {
  actor?: ActorRef;
  time?: string;
  extra?: ReactNode;
  /** Outside person: render the grey letter avatar instead of the actor mark. */
  personName?: string;
  variant?: "default" | "a2a";
}) {
  const avatar = personName ? <Pav name={personName} /> : actor ? <Aic actor={actor} /> : null;
  const name = personName ?? actor?.name ?? "";
  const hue = hueOf(actor?.color);
  return (
    <div className={`nl${variant === "a2a" ? " a2a" : ""}`}>
      {avatar}
      {hue != null && actor?.kind === "agent" ? (
        <b className="agn" style={{ "--h": String(hue) } as React.CSSProperties}>
          {name}
        </b>
      ) : (
        <b>{name}</b>
      )}
      {time ? <span className="t">{time}</span> : null}
      {extra}
    </div>
  );
}
