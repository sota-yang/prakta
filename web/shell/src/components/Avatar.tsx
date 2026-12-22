import type { CSSProperties } from "react";
import { Icon, type IconName } from "../icons";
import { hueOf, type ActorRef } from "../api/types";

/** Agent colour hue inline style, matching `aic()` in the prototype. */
export function hueStyle(hue?: number): CSSProperties {
  return hue == null ? {} : ({ "--h": String(hue) } as CSSProperties);
}

export type AicSize = "base" | "sm" | "xs";

const sizeClass: Record<AicSize, string> = {
  base: "",
  sm: "sm",
  xs: "xs",
};

/**
 * Identity mark: an Agent is a round tinted glyph in its own colour; a worker
 * is a dark square with its engine mark; the owner is a round accent mark.
 * Mirrors `aic(id, cls)` (prototype L1384).
 */
export function Aic({
  actor,
  size = "base",
  className,
}: {
  actor: ActorRef;
  size?: AicSize;
  className?: string;
}) {
  const cls = ["aic", sizeClass[size], className].filter(Boolean).join(" ");
  if (actor.kind === "owner") {
    return (
      <span className={`${cls} me`} aria-hidden="true">
        <Icon name="person" />
      </span>
    );
  }
  if (actor.kind === "worker") {
    const icon = (actor.icon ?? actor.id ?? "cc") as IconName;
    return (
      <span className={`${cls} eng`} aria-hidden="true">
        <Icon name={icon} />
      </span>
    );
  }
  return (
    <span className={`${cls} agt`} style={hueStyle(hueOf(actor.color))} aria-hidden="true">
      <Icon name={(actor.icon as IconName) ?? "person"} />
    </span>
  );
}

/** Outside person: grey circle with the first character of the name (prototype `pav`). */
export function Pav({ name, className }: { name: string; className?: string }) {
  const ch = name.replace(/^@/, "").slice(0, 1).toUpperCase();
  return (
    <span className={`pav${className ? ` ${className}` : ""}`} aria-hidden="true">
      {ch}
    </span>
  );
}

/** The brand squircle with a centred P (prototype MARK, L1366). */
export function LogoMark({ className = "mark" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 32 32" aria-hidden="true">
      <path
        d="M16 0C27.6 0 32 4.4 32 16S27.6 32 16 32 0 27.6 0 16 4.4 0 16 0Z"
        fill="var(--ink)"
      />
      <text
        x="16"
        y="22"
        textAnchor="middle"
        fontFamily="Geist,sans-serif"
        fontSize="17"
        fontWeight="700"
        fill="var(--on-ink)"
      >
        P
      </text>
    </svg>
  );
}

/** Colour dot for the colour menu (prototype `.cdot`). */
export function ColorDot({ hue }: { hue: number }) {
  return <span className="cdot" style={hueStyle(hue)} aria-hidden="true" />;
}
