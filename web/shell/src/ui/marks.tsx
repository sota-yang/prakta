import { hueOf, type ActorRef } from "../api/types";
import { Icon, type IconName } from "../icons";
import { BrandMark } from "../icons/brand";
import { cx } from "./controls";

type MarkSize = "" | "l" | "m" | "xl" | "xxl";

type Face = { icon?: string | null; color?: string | null };

/** A Bot: its glyph on a tint of its own hue. */
export function BotMark({ bot, size = "" }: { bot: Face | null | undefined; size?: MarkSize }) {
  return (
    <span className={cx("av", size)} style={{ "--h": String(hueOf(bot?.color) ?? 165) } as React.CSSProperties} aria-hidden="true">
      <Icon name={(bot?.icon as IconName) || "auto"} />
    </span>
  );
}

/** Whoever did something: a Bot, an engine, the owner, someone else. */
export function ActorMark({ actor, size = "" }: { actor: ActorRef; size?: MarkSize }) {
  if (actor.kind === "worker") return <BrandMark name={actor.icon ?? actor.id} size={size} />;
  if (actor.kind === "agent") return <BotMark bot={actor} size={size} />;
  return (
    <span className={cx("av you", size)} aria-hidden="true">
      <Icon name="person" />
    </span>
  );
}

export function PluginMark({ icon, id, size = "" }: { icon?: string | null; id: string; size?: MarkSize }) {
  return <BrandMark name={icon || id} size={size} />;
}

/** The product's own mark: work leaves the trunk, goes round its owner and comes back. `brand/` has it as files. */
export function Logo({ size = "" }: { size?: "" | "s" | "xl" }) {
  return (
    <span className={cx("mk", size)} aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none">
        <path d="M7.2 18.95V9.85A4.8 4.8 0 1 1 12 14.65" stroke="currentColor" strokeWidth="2.7" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="12" cy="9.85" r="1.7" fill="#ff9a4d" />
      </svg>
    </span>
  );
}
