import type { CSSProperties } from "react";
import { Icon, type IconName } from "../icons";
import { BrandMark, type BrandSize } from "../icons/brand";
import { hueOf, type ActorRef } from "../api/types";

/** An assistant's hue as the inline variable its tint is drawn from. */
export function hueStyle(hue?: number): CSSProperties {
  return hue == null ? {} : ({ "--h": String(hue) } as CSSProperties);
}

export type AicSize = BrandSize;

/**
 * Identity mark: an assistant is a round glyph tinted with its own hue, a
 * coding agent its engine's brand mark, the owner a round accent mark.
 */
export function Aic({ actor, size = "base", className }: { actor: ActorRef; size?: AicSize; className?: string }) {
  if (actor.kind === "worker") return <BrandMark name={actor.icon ?? actor.id ?? "cc"} size={size} />;
  const cls = ["aic", size, actor.kind === "owner" ? "me" : "", className].filter(Boolean).join(" ");
  const tint = actor.kind === "owner" ? undefined : hueStyle(hueOf(actor.color));
  return (
    <span className={cls} style={tint} aria-hidden="true">
      <Icon name={actor.kind === "owner" ? "person" : ((actor.icon as IconName) ?? "person")} />
    </span>
  );
}

/** Outside person: grey circle with the first character of the name. */
export function Pav({ name, className }: { name: string; className?: string }) {
  const ch = name.replace(/^@/, "").slice(0, 1).toUpperCase();
  return (
    <span className={`pav${className ? ` ${className}` : ""}`} aria-hidden="true">
      {ch}
    </span>
  );
}

/** The brand squircle with a centred P . */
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

/** Colour dot for the colour menu . */
export function ColorDot({ hue }: { hue: number }) {
  return <span className="cdot" style={hueStyle(hue)} aria-hidden="true" />;
}
